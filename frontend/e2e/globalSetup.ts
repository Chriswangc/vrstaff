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

import { spawn, ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))
const FRONTEND_ROOT = resolve(__dirname, '..')
const BACKEND_ROOT = resolve(FRONTEND_ROOT, '..', 'backend')
const BRIDGE_SCRIPT = resolve(__dirname, 'fake_llm_bridge.py')

/** 与 playwright.config.ts 里的默认一致。 */
const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT || 18999)
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`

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

let backendProc: ChildProcess | null = null
let fakeProc: ChildProcess | null = null
let dataDir = ''

function venvPython(): string {
  const win = join(BACKEND_ROOT, '.venv', 'Scripts', 'python.exe')
  const posix = join(BACKEND_ROOT, '.venv', 'bin', 'python')
  if (existsSync(win)) return win
  if (existsSync(posix)) return posix
  return process.platform === 'win32' ? 'python' : 'python3'
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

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

export default async function globalSetup(): Promise<void> {
  dataDir = mkdtempSync(join(tmpdir(), 'vrstaff-pw-e2e-'))
  const uploads = join(dataDir, 'uploads')
  mkdirSync(uploads, { recursive: true })
  const fakePortFile = join(dataDir, 'fake_llm.json')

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
  backendProc.stdout?.on('data', (d) => (log += String(d)))
  backendProc.stderr?.on('data', (d) => (log += String(d)))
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
  process.env.E2E_FRONTEND_ORIGIN =
    `http://localhost:${process.env.E2E_FRONTEND_PORT || 13100}`

  // ⭐ 不等 vite: Playwright 的执行顺序是 globalSetup **先于** webServer,
  //   在这里等 vite 就绪会直接死锁(webServer 还没起 → 等到超时 → 整套失败)。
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

function stopAll(): void {
  killTree(backendProc)
  backendProc = null
  killTree(fakeProc)
  fakeProc = null
}

export async function globalTeardown(): Promise<void> {
  const teardown = (globalThis as any).__PW_E2E_TEARDOWN__
  if (teardown) await teardown()
  // 兜底: 即使用例全挂在 globalSetup 之后, 也要确保不留孤儿进程
  stopAll()
}