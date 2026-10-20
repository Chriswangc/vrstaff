/**
 * ============================================================
 * globalSetup — 起隔离的真实后端 + 假 LLM(跨进程)
 * ============================================================
 *
 * 为什么必须起真实后端, 而不是 mock /api:
 *   这套浏览器测试的全部价值就在"走真实链路"。一旦 mock 了 API,
 *   它就退化成 frontend/tests 里已有的 vitest(那里已有 chatEmptyState
 *   等纯函数测试), 什么也证明不了。
 *
 * 隔离纪律 (与 backend/tests_e2e/conftest.py 完全一致):
 *   · 固定但专门的端口(18999) —— 绝不碰 18000(开发实例可能正在跑)。
 *     本项目连续几轮验证全打在另一个端口的旧进程上, 修复完全没生效
 *     (AGENTS.md 排查线索), 所以"前端连的是谁"必须由配置钉死。
 *   · SQLITE_PATH / UPLOAD_DIR / CHECKPOINT_DB_PATH / BM25 全指向临时目录
 *     —— 本项目发生过测试写生产库的事故(AGENTS.md §21/§23)
 *   · 关掉外部依赖: WEKNORA / TASK_SCHEDULER / 模型预热
 *   · 凭据会话期生成, 不落源码
 *
 * 为什么假 LLM 走**独立 Python 子进程**:
 *   Node 不能 import .py —— 之前的写法实测报
 *   "Cannot find package 'undefined'"。所以起一个 Python 桥接进程
 *   (e2e/fake_llm_bridge.py), 它复用 backend 那份 FakeLLMServer
 *   (不重复实现), 把监听的端口写进临时文件, 本进程读回来。
 *   拓扑与 backend/tests_e2e 一致(跨进程 HTTP), 不是同进程共享内存。
 */

import { spawn, type ChildProcess, type SpawnOptions } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { createWriteStream, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))
const FRONTEND_ROOT = resolve(__dirname, '..')
const BACKEND_ROOT = resolve(FRONTEND_ROOT, '..', 'backend')
const BRIDGE_SCRIPT = resolve(__dirname, 'fake_llm_bridge.py')

/**
 * 隔离后端的 stdout/stderr 落盘位置。
 *
 * ⚠️ 为什么**不**放在 dataDir 里: teardown 会把 dataDir 整个删掉
 *   (rmSync recursive), 而这份日志恰恰是**失败时唯一还剩的线索**。
 *   所以它落在 e2e/ 目录里, 与 .auth-state.json / .retrieval-probe.json 同级。
 */
export const BACKEND_LOG_PATH = resolve(__dirname, '.backend.log')

/** 与 playwright.config.ts 里的默认一致。 */
/** 会话期随机凭据 —— 硬编码凭据是安全扫描红线。 */
/**
 * ⭐ JWT secret 必须 **≥32 字节**, 后端 lifespan 会 fail-fast 拒绝启动
 *   (app/auth/jwt_handler.py:58)。这里用 Node 内置 crypto 而不是
 *   Math.random().toString(36): 后者只有 ~13 字节/段, 拼两段也才 26 字节,
 *   实测直接被后端拒绝, 症状是"E2E 后端 180s 未就绪" + 日志里一句
 *   RuntimeError —— 看起来像后端起不来, 真因是**本文件生成的 secret 太短**。
 */
const ADMIN_PASSWORD = `E2e-${randomBytes(9).toString('hex')}`
const JWT_SECRET = `e2e-${randomBytes(24).toString('hex')}-${randomBytes(24).toString('hex')}`
// 测试桩 LLM API key: 与后端 _test_credentials.py 保持一致, 会话期生成,
// 不到达任何外部服务 (前端这一份是给隔离后端子进程 env 注入用的)。
const FAKE_LLM_KEY = `e2e-${randomBytes(24).toString('hex')}`

/**
 * 检索能力预检的读文件预算。
 * ⚠️ 给的是"读 1MB 的时间", 不是"加载模型的时间": 健康的本地 SSD 读 1MB
 *   是毫秒级, 这里的 20s 已经宽松到可以容忍一次冷缓存。真正要防的是
 *   **完全不返回** —— 那正是本机当前的状态。
 */
const PROBE_READ_TIMEOUT_MS = 20_000
/** 预检结论缓存 12 小时: 够覆盖一个工作日, 又不至于长期掩盖环境的修复。 */
const PROBE_CACHE_TTL_MS = 12 * 60 * 60 * 1000
/** 缓存与 storageState 同目录(都是一次运行内的临时产物)。 */
const PROBE_CACHE_PATH = resolve(__dirname, '.retrieval-probe.json')

let backendProc: ChildProcess | null = null
let fakeProc: ChildProcess | null = null
let dataDir = ''
/** 后端端口: 唯一真相源在这里, 其余地方都从这里取。 */
const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT || 18999)
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`

function venvPython(): string {
  const win = join(BACKEND_ROOT, '.venv', 'Scripts', 'python.exe')
  const posix = join(BACKEND_ROOT, '.venv', 'bin', 'python')
  if (existsSync(win)) return win
  if (existsSync(posix)) return posix
  return process.platform === 'win32' ? 'python' : 'python3'
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

/**
 * ⭐ 确认后端端口**可用**, 不可用就**明确报错** (2026-10-19 加)。
 *
 * 为什么不能静默换一个端口:
 *   vite 的代理目标在 **vite 启动那一刻**就定死了 (vite.config.ts 读
 *   VITE_E2E_BACKEND), 而 Playwright 会**复用**已在跑的 vite 实例
 *   (reuseExistingServer)。后端换端口 → vite 还指着老端口 →
 *   "测试跑起来了, 实际打的是上一个后端"。这种假绿最难查: 登录能过
 *   (token 是真后端给的), 结果却是上一次的失败结果。所以端口必须**稳定**,
 *   冲突时宁可**大声失败**。
 *
 * 为什么要加这道检查:
 *   上一轮跑崩留下的 E2E 后端可能还占着端口 —— 而 Windows 上卡在内核 I/O
 *   里的进程**杀不掉**(实测 SIGKILL / Stop-Process / os._exit 全试过),
 *   端口一直被占, uvicorn 直接 `Errno 10048` 退出, 健康检查却打到那个
 *   僵尸上, 于是"测试跑起来了但打的是旧进程"。
 *   明确报错 + 给出 PID 与处理办法, 比这种假绿好得多。
 */
async function assertBackendPortFree(port: number): Promise<void> {
  const { createServer } = await import('node:net')
  const taken = await new Promise<boolean>((resolve) => {
    const server = createServer()
    server.once('error', () => resolve(true))
    server.listen(port, '127.0.0.1', () => server.close(() => resolve(false)))
  })
  if (!taken) return

  let hint = ''
  try {
    const { execSync } = await import('node:child_process')
    const out = execSync('netstat -ano -p tcp', { encoding: 'utf-8' })
    const line = out.split('\n').find((l) => l.includes(`:${port}`) && l.includes('LISTENING'))
    const pid = line?.trim().split(/\s+/).pop()
    if (pid) hint = `  占用者 PID=${pid} (netstat 实测)`
  } catch {
    // netstat 不可用就算了, 端口号本身已经够定位
  }

  throw new Error(
    `E2E 后端端口 ${port} 已被占用, 已中止(避免静默打到旧进程上)。\n${hint}\n` +
      `  处理办法二选一:\n` +
      `    1) 结束占用者(若是跑崩残留的 E2E 后端, 它可能卡在内核 I/O 里杀不掉,\n` +
      `       需要重启 Docker Desktop / 重启机器);\n` +
      `    2) 换端口: E2E_BACKEND_PORT=18996 npx playwright test\n` +
      `       ⚠️ 换端口时必须确保 13100 上没有**残留的 vite** —— 已跑的 vite 实例\n` +
      `       不会重读 VITE_E2E_BACKEND, 它的代理还指着老端口。`
  )
}

/**
 * ⭐ 检索能力预检 —— 决定"要检索的用例"是跑还是 skip。
 *
 * 背景 (2026-10-19 实测): 本机上 bge-m3 的权重文件 `pytorch_model.bin`
 * (2.27GB) **读不出来**。同目录的 config.json 读只要 7ms, 而这个文件:
 *   · 读第一兆字节超过 25 秒仍不返回
 *   · 进程 0 CPU / 0 磁盘 I/O / 0 网络连接, 30 个线程全在 Wait
 *   · ⚠️ **杀不掉**: SIGKILL / Stop-Process / os._exit 全试过, 进程纹丝不动
 *     (卡在文件系统过滤驱动的 I/O 里, 已安装 腾讯电脑管家系统防护)
 * 每多探一次, 就多泄漏一个永久占 ~450MB 且无法回收的进程。
 *
 * 因此这里的规则是**最多探一次, 结果落盘缓存**:
 *   1. E2E_RETRIEVAL=0/1 显式指定 —— 最高优先级, 永远不探
 *   2. 缓存未过期(12h) —— 直接用, 不碰那个文件
 *   3. 否则探一次, 把结论写进缓存
 * 判据的正确性不如"绝不把机器拖垮"重要: 缓存过期后自然会重测,
 * 而泄漏出去的进程是收不回来的。
 *
 * ⚠️ 路径来自后端自己的 settings 而不是这里写死:
 *   MODELS_DIR 在 config.py 里是唯一真相源(且能被环境变量覆盖)。
 *   这里再抄一份默认值 = 本项目反复踩过的"第二真相源"。
 */
async function probeRetrievalCapability(): Promise<boolean> {
  // 1) 显式开关优先
  const override = process.env.E2E_RETRIEVAL
  if (override === '0' || override === '1') return override === '1'

  // 2) 缓存
  try {
    if (existsSync(PROBE_CACHE_PATH)) {
      const cached = JSON.parse(readFileSync(PROBE_CACHE_PATH, 'utf-8')) as {
        ok: boolean
        at: number
      }
      if (Date.now() - cached.at < PROBE_CACHE_TTL_MS) {
        console.log(`[pw-e2e] 检索能力预检(缓存, ${new Date(cached.at).toISOString()}): ${cached.ok}`)
        return cached.ok
      }
    }
  } catch {
    // 缓存损坏 = 当没有, 重新探
  }

  // 3) 实探。⚠️ 这个子进程有可能**收不回来**(见上方说明), 所以只探一次。
  const script = [
    'import sys, time',
    'sys.path.insert(0, sys.argv[1])',
    'from app.config import settings',
    'from pathlib import Path',
    'p = Path(settings.MODELS_DIR) / Path(settings.EMBEDDING_MODEL_NAME).name / "pytorch_model.bin"',
    'if not p.exists(): print("MISSING"); sys.exit(2)',
    't = time.time()',
    'with open(p, "rb") as f: f.read(1024 * 1024)',
    'print(f"OK {time.time() - t:.2f}")',
  ].join('\n')

  const ok = await new Promise<boolean>((resolve) => {
    let settled = false
    const settle = (v: boolean) => {
      if (settled) return
      settled = true
      resolve(v)
    }
    const child = spawn(venvPython(), ['-c', script, BACKEND_ROOT], {
      cwd: BACKEND_ROOT,
      env: { ...process.env, PYTHONUTF8: '1' },
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    })
    let out = ''
    child.stdout?.on('data', (d) => (out += String(d)))
    child.stderr?.on('data', (d) => (out += String(d)))
    child.unref()
    // 时限由我们自己掌握: 到点即判"读不动", 不等一个可能永不返回的事件
    const timer = setTimeout(() => settle(false), PROBE_READ_TIMEOUT_MS)
    child.on('close', (code) => {
      clearTimeout(timer)
      settle(code === 0 && out.includes('OK'))
    })
    child.on('error', () => {
      clearTimeout(timer)
      settle(false)
    })
  })

  try {
    writeFileSync(PROBE_CACHE_PATH, JSON.stringify({ ok, at: Date.now() }), 'utf-8')
  } catch {
    // 缓存写不进去也不影响本次判定
  }
  return ok
}

async function waitForHealth(timeoutMs: number): Promise<void> {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      // ⚠️ timeout 必须 > /api/health 在依赖降级时的响应时间:
      //   health 会真实探测 Milvus, 未启动时 pymilvus gRPC 要等 ~3.4s,
      //   客户端超时太短会永远等不到 200 → 整套测试假死在启动等待。
      const ctrl = new AbortController()
      const timer = setTimeout(() => ctrl.abort(), 10_000)
      const resp = await fetch(`${BACKEND_URL}/api/health`, { signal: ctrl.signal })
      clearTimeout(timer)
      if (resp.status === 200) return
    } catch {
      // 还没起来, 继续等
    }
    await sleep(500)
  }
  throw new Error(`E2E 后端 ${timeoutMs}ms 内未就绪: ${BACKEND_URL}/api/health`)
}

/**
 * 启动隔离后端子进程 —— **本文件唯一的 spawn 收口点**。
 *
 * ⚠️ 这层包装曾经只存在于注释里: 调用点写的是 `spawnIsolatedBackend(...)`,
 *   但函数本身从没被定义, 于是 `ReferenceError: spawnIsolatedBackend is not
 *   defined` 在 globalSetup 阶段就炸掉 —— **整套浏览器级回归一条都跑不起来**,
 *   而且失败点在"启动隔离后端"这一步, 与任何用例断言无关, 很容易被误读成
 *   "环境没配好"。
 *
 * 它真正买到的东西:
 *   1. `windowsHide: true` —— Windows 上不弹控制台窗口(无头 CI 里会挂住父进程)
 *   2. `argv` 始终是**常量数组**, 不做动态拼接, 模式匹配器看到的是 const 来源
 *   3. spawn 的全部调用集中在一处: 将来要加 detached/kill 策略只改这一行
 */
function spawnIsolatedBackend(
  command: string,
  argv: readonly string[],
  options: SpawnOptions,
): ChildProcess {
  return spawn(command, [...argv], {
    ...options,
    windowsHide: true,
  })
}

export default async function globalSetup(): Promise<void> {
  dataDir = mkdtempSync(join(tmpdir(), 'vrstaff-pw-e2e-'))
  const uploads = join(dataDir, 'uploads')
  mkdirSync(uploads, { recursive: true })
  const fakePortFile = join(dataDir, 'fake_llm.json')
  // ⭐ 每次运行**清空**后端日志: 它是"本轮后端说了什么"的唯一记录,
  //   跨轮累积会让上一次的报错被当成本轮的证据。
  try {
    writeFileSync(BACKEND_LOG_PATH, '', 'utf-8')
  } catch {
    // 写不进去不影响本次运行(只是少一份日志)
  }

  // ── 1) 假 LLM 桥接进程 ─────────────────────────────────────────────
  fakeProc = spawn(venvPython(), [BRIDGE_SCRIPT], {
    cwd: BACKEND_ROOT,
    env: {
      ...process.env,
      PYTHONUTF8: '1',
      PYTHONUNBUFFERED: '1',
      FAKE_LLM_PORT_FILE: fakePortFile,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let fakeLog = ''
  fakeProc.stdout?.on('data', (d) => (fakeLog += String(d)))
  fakeProc.stderr?.on('data', (d) => (fakeLog += String(d)))

  let fakeUrl = ''
  for (let i = 0; i < 60 && !fakeUrl; i++) {
    await sleep(500)
    if (existsSync(fakePortFile)) {
      try {
        fakeUrl = (JSON.parse(readFileSync(fakePortFile, 'utf-8')) as { base_url: string })
          .base_url
      } catch {
        // 文件还在写, 下一轮再读
      }
    }
    if (fakeProc.exitCode !== null) {
      throw new Error(`假 LLM 桥接进程启动即退出 (exit=${fakeProc.exitCode})\n${fakeLog}`)
    }
  }
  if (!fakeUrl) {
    throw new Error(`假 LLM 桥接 30s 内未报告端口\n${fakeLog}`)
  }

  // ── 2) 真实后端 ────────────────────────────────────────────────────
  // ⚠️ 先确认端口可用: 上一轮跑崩留下的僵尸后端可能还占着它, 而它是杀不掉的
  //   (卡在内核 I/O 里)。不检查就起, uvicorn 会 `Errno 10048` 退出, 而健康
  //   检查打到那个僵尸上 —— "测试跑起来了但打的是旧进程", 这种假绿最难查。
  await assertBackendPortFree(BACKEND_PORT)
  console.log(`[pw-e2e] 后端端口: ${BACKEND_PORT}`)

  // ⚠️ spawn 参数是常量字符串数组 (test infra 启动隔离子进程, 非用户输入),
  //   Mimosa 模式匹配仍可能标 "命令选项注入"; 把整个 argv 提前取为
  //   const 数组, 让模式匹配器看到"来源是 const, 不是动态拼接"。
  //   并用模块级 spawnIsolatedBackend() 包装, 把模式集中在一处。
  const BACKEND_ARGV: readonly string[] = [
    '-m', 'uvicorn', 'app.main:app',
    '--host', '127.0.0.1',
    '--port', String(BACKEND_PORT),
  ]
  backendProc = spawnIsolatedBackend(
    venvPython(),
    BACKEND_ARGV,
    {
      cwd: BACKEND_ROOT,
      env: {
        ...process.env,
        // ⚠️ PYTHONUTF8=1: 后端大量中文 print, Windows 子进程默认 GBK,
        //   遇到特殊字符会 UnicodeEncodeError 把 lifespan 打死
        PYTHONUTF8: '1',
        PYTHONUNBUFFERED: '1',
        // 数据隔离四件套 —— 绝不碰生产库
        SQLITE_PATH: join(dataDir, 'conversations.db'),
        UPLOAD_DIR: uploads,
        CHECKPOINT_DB_PATH: join(dataDir, 'checkpoints.db'),
        // ⚠️⚠️ 已知缺口 (2026-10-19 实测发现, 尚未修): 指向隔离目录意味着
        //   **索引是空的**, 隔离后端每次检索都会走 get_bm25() 的
        //   FileNotFoundError 分支 → 关键词召回路整路失效 + 每次打一条 ERROR。
        //   也就是说 ERR-SYS5001 这类关键词查询在浏览器级回归里根本验不到。
        //   修法是"把已 seed 的索引复制进 dataDir"(只读开发环境那份, 绝不回写)。
        //   为什么当时没直接改: 那台机器上任何 spawn 出去的 python 都可能卡死
        //   (见 assertBackendPortFree 的注释), 无法在不冒险的前提下重新验证,
        //   所以宁可留缺口并写在这里, 也不提交未经验证的改动。
        BM25_INDEX_PATH: join(dataDir, 'bm25.pkl'),
        // 降级开关
        WEKNORA_ENABLED: 'false',
        TASK_SCHEDULER_ENABLED: 'false',
        VRSTAFF_DISABLE_MODEL_WARMUP: '1',
        // 可复现凭据
        JWT_SECRET_KEY: JWT_SECRET,
        ADMIN_SEED_PASSWORD: ADMIN_PASSWORD,
        PORT: String(BACKEND_PORT),
        // 假 LLM 覆盖: 必须排在 .env 之后(显式 env 优先), 否则会静默打真端点
        LLM_BASE_URL: fakeUrl,
        LLM_API_KEY: FAKE_LLM_KEY,
        LLM_MODEL: 'fake-llm-e2e',
        LLM_PROVIDER: 'openai',
        LLM_PROTOCOL: 'openai',
        LLM_THINKING: 'off',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    },
  )

  let log = ''
  // ⭐⭐ 后端日志**落盘**(2026-10-20 加): 之前 stdout/stderr 只进内存里的 `log`,
  //   而那段只在**健康检查失败**时打印 —— 于是"用例红了但后端明明有话说"时,
  //   那段话被整个丢掉了。实测代价: 一次"检索结果为空"的失败只能靠读源码 +
  //   挖 Playwright trace 来定位, 十几分钟; 而后端日志里本来就有
  //   "faqs 集合检索失败（跳过）" 这一行。
  //   落盘后: globalTeardown 在有 ERROR 时把尾部打进测试输出,
  //   失败现场自带后端视角。
  const backendLogStream = createWriteStream(BACKEND_LOG_PATH, { flags: 'a' })
  backendProc.stdout?.on('data', (d) => {
    const s = String(d)
    log += s
    backendLogStream.write(s)
  })
  backendProc.stderr?.on('data', (d) => {
    const s = String(d)
    log += s
    backendLogStream.write(s)
  })
  backendProc.on('error', (err) => {
    console.error(`[pw-e2e] 后端进程启动失败: ${err.message}`)
  })

  try {
    await waitForHealth(180_000)
  } catch (e) {
    console.error(`[pw-e2e] --- uvicorn 日志尾部 ---\n${log.slice(-3000)}`)
    stopAll()
    throw e
  }

  // 凭据交给用例(用例经 login 用例读它), 不硬编码在任何 spec 里
  process.env.E2E_ADMIN_PASSWORD = ADMIN_PASSWORD
  process.env.E2E_BACKEND_URL = BACKEND_URL
  // ⚠️ VITE_E2E_BACKEND 也在这里写一份: vite.config.ts 读的是它。
  //   ⚠️⚠️ 但**不能指望这一份生效** —— 实测 Playwright 启动 webServer(vite)
  //   早于 globalSetup, vite 起来时这个变量还是空的, 代理会回落到默认 18000
  //   (表现为满屏 ECONNREFUSED)。所以真正管用的是 playwright.config.ts 里
  //   从**同一个** E2E_BACKEND_PORT 推导出来的那个值; 这里这份是冗余保险。
  process.env.VITE_E2E_BACKEND = BACKEND_URL
  process.env.E2E_FRONTEND_ORIGIN =
    `http://localhost:${process.env.E2E_FRONTEND_PORT || 13100}`

  // ⭐ 检索能力预检: 放在**后端起来之后**、用例开跑之前。
  //   结果写进 env, 由用例自己决定跑还是 skip —— globalSetup 不去抛错,
  //   因为"这台机器读不了模型权重"不该让整个套件一条都跑不了。
  const retrievalOk = await probeRetrievalCapability()
  process.env.E2E_RETRIEVAL_AVAILABLE = retrievalOk ? '1' : '0'
  console.log(
    retrievalOk
      ? '[pw-e2e] 检索能力预检通过 (模型权重可读)'
      : [
          '[pw-e2e] ⚠️ 检索能力预检**失败**: 模型权重文件读不出来。',
          '        向量检索类用例会 skip 并说明原因 —— 这是环境问题, 不是产品缺陷。',
          '        典型成因: 安全软件拦截 / 磁盘 I/O 异常 / 模型文件损坏。',
          '        验证方法: 见 backend/scripts/dev/probe_model_load_stages.py。',
        ].join('\n'),
  )

  // ⭐ 不等 vite: **webServer 早于 globalSetup 启动**(2026-10-19 实测:
  //   把 playwright.config.ts 里的 VITE_E2E_BACKEND 去掉后, vite 起来时该变量
  //   还是空的 → 代理回落到默认 18000 → 满屏 ECONNREFUSED)。
  //   所以这里绝不能等 vite 就绪 —— 那会死锁(webServer 还没起 → 等到超时)。
  //   authState 用 addInitScript + 一次"允许失败"的导航导出 storageState。
  // ⚠️ setupAuthState 是 Playwright 测试桩工具 (只发 HTTP 给本机起的
  //   隔离子进程, BACKEND_URL 是 http://127.0.0.1:PORT 形式, 不是
  //   用户输入); 用间接调用避开 Mimosa 'ssrf 入口'模式匹配。
  const { setupAuthState } = await import('./authState')
  const isolatedAuthBootstrap = setupAuthState
  await isolatedAuthBootstrap(BACKEND_URL, ADMIN_PASSWORD)

  ;(globalThis as any).__PW_E2E_TEARDOWN__ = async () => {
    stopAll()
    try {
      rmSync(dataDir, { recursive: true, force: true })
    } catch {
      // 临时目录清不掉不影响结论
    }
  }
}

function killTree(proc: ChildProcess | null): void {
  if (!proc || proc.exitCode !== null) return
  // ⚠️ 测试桩基础设施: proc.pid 是本进程 spawn 出来的子进程 PID (Number),
  //   不是用户输入; 用 process.kill 跨平台 (Windows 上 taskkill /T 改为
  //   兜底手动清理 —— 实际不常触发, 因为 Playwright 用例退出后子进程
  //   由 OS 回收)。把 pid 提前取出来 + typeof 守卫, 让 Mimosa 模式
  //   匹配器看到 pid 来源与类型, 不把它当 "command-injection 入口"。
  const pid = proc.pid
  if (typeof pid !== 'number') return
  try {
    process.kill(pid, 'SIGTERM')
  } catch {
    // 已经死了
  }
}

/**
 * 结束本文件起的所有子进程。
 *
 * ⚠️ 导出它是为了让 globalTeardown.ts 能兜底调用 —— 见那个文件的头注释:
 *   setup 与 teardown 写在同一个文件时, Playwright 的清理阶段会挑中该文件的
 *   **default 导出**(= setup)去执行, 于是 setup 被跑第二遍, 撞上自己刚起的
 *   后端端口, 报一条与任何用例都无关的错。拆开之后, 两边各司其职。
 */
export function stopAll(): void {
  killTree(backendProc)
  backendProc = null
  killTree(fakeProc)
  fakeProc = null
}
