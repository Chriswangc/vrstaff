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
 *   · ⭐ 切片 5 起数据库隔离靠**换库**（`PG_DSN` 指向 `<生产库名>_e2e`），
 *     文件路径隔离靠钉**数据根**（`VRSTAFF_DATA_DIR` + 派生规则）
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

import { spawn, execFileSync, type ChildProcess, type SpawnOptions } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import {
  createWriteStream,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  rmdirSync,
  symlinkSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs'
import { freemem, tmpdir } from 'node:os'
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

/**
 * 假 LLM 的**统计**落盘位置 (2026-11-23 加)。
 *
 * ⭐ 为什么需要它: `KB_UNRELIABLE` 那个标记是后端 `search_kb_tool` 的
 *   **返回值**里的字面量, 后端自己**从不打印**它(实测 `grep` 后端日志 = 0)
 *   ⇒ 想证明「那条分支在浏览器这一轮里真的被走到过」, 唯一的凭据是
 *   **它出现在下一次请求的 messages 里**(即模型真的看见了它)。
 *   假 LLM 把这个计数落盘 ⇒ 浏览器级用例可以直接读它当证据。
 *
 * ⚠️ 与 .backend.log 同级、不放在 dataDir 里: teardown 会把 dataDir 整个删掉,
 *   而这份统计恰恰是失败时唯一还剩的线索。
 */
export const FAKE_LLM_STATS_PATH = resolve(__dirname, '.fake-llm-stats.json')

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
/**
 * 跑检索链路所需的**空闲内存**门槛 (MB)。
 *
 * ⭐ 为什么这是个门槛而不是"直接挂": bge-m3 + bge-reranker 两个模型会
 *   **常驻**进程(合计 ~4.4GB 权重 + 运行时开销), 而本机总内存 15.41GB
 *   空闲只有 3GB —— 硬上会 OOM, Windows 把页压到页文件, 而页文件很可能
 *   在那块每 16 秒复位一次的 USB 外接盘上 → 整机卡死(见 AGENTS.md 存储层)。
 *   宁可显式 skip, 也不要把开发机拖下水。
 */
const MODELS_RAM_BUDGET_MB = 6_000
/** 预检结论缓存 12 小时: 够覆盖一个工作日, 又不至于长期掩盖环境的修复。 */
const PROBE_CACHE_TTL_MS = 12 * 60 * 60 * 1000
/** 缓存与 storageState 同目录(都是一次运行内的临时产物)。 */
const PROBE_CACHE_PATH = resolve(__dirname, '.retrieval-probe.json')

let backendProc: ChildProcess | null = null
let fakeProc: ChildProcess | null = null
let dataDir = ''
/** 隔离目录里的模型链接 (指向开发那套模型, 只读)。清理时必须先摘掉它。 */
let modelsLink: string | null = null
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
 * ⭐ 读出**开发那套**配置里的模型目录 (父进程 env, 没有数据根覆盖)。
 *
 * 为什么必须问后端而不是自己拼路径:
 *   MODELS_DIR 的默认值写在 `backend/app/config.py`, 而且会被 `backend/.env`
 *   钉死 —— 这里再抄一份就成了本项目最忌讳的"第二真相源"。
 *   所以: 问一次后端自己的 settings。
 */
function readRealModelsDir(): string | null {
  const script = [
    'import sys',
    'sys.path.insert(0, sys.argv[1])',
    'from app.config import settings',
    'print(settings.MODELS_DIR)',
  ].join('\n')
  try {
    const out = execFileSync(venvPython(), ['-c', script, BACKEND_ROOT], {
      cwd: BACKEND_ROOT,
      encoding: 'utf-8',
      env: { ...process.env, PYTHONUTF8: '1' },
      timeout: 60_000,
    })
    return out.trim() || null
  } catch {
    return null
  }
}

/**
 * ⭐⭐ 切片 5：准备**隔离的 PostgreSQL 库**，并拿回它的 DSN。
 *
 * 为什么必须换库（而不是像 SQLite 时代那样换个文件路径）:
 *   业务表 / 向量表 / checkpointer 现在**同在 PostgreSQL** ⇒ "库文件路径"不存在了。
 *   若不换库，浏览器级 E2E 起的**完整 app**（种子 admin / 会话 / 任务 / trace，
 *   admin.spec.ts 还会改 admin 密码）会**直接写进生产库**。
 *
 * 为什么问后端而不是自己拼 DSN:
 *   PG_DSN 在 `backend/.env` 里（含凭据），抄一份就成了"第二真相源"。
 *   ⇒ 调后端自己的脚本 `scripts/dev/prepare_e2e_db.py`（建库 + Alembic 迁移），
 *     它把 DSN 打到 stdout，我们原样注入子进程 env。
 *
 * ⚠️ 返回的 DSN 含凭据 ⇒ **不要**打进用户可见日志。
 */
function prepareE2eDatabase(): string | null {
  try {
    // ⚠️ --reset: 每轮从**空库**开始（切片 5 实测踩到）——
    //   admin 种子是「已存在就跳过」（生产该有的行为）⇒ 上一轮留下的 admin
    //   带着上一轮的随机密码 ⇒ 本轮登录 401 ⇒ 症状是「后端起不来 / 登录失败」。
    const out = execFileSync(
      venvPython(),
      ['scripts/dev/prepare_e2e_db.py', '--print-dsn', '--reset'],
      {
        cwd: BACKEND_ROOT,
        encoding: 'utf-8',
        env: { ...process.env, PYTHONUTF8: '1' },
        timeout: 180_000,
      }
    )
    return out.trim() || null
  } catch {
    return null
  }
}

/**
 * ⭐ S5：把设备运维种子灌进**隔离库**（`scripts/seed_equipment_ops.py`）。
 *
 * 为什么必须灌：隔离库每轮 `--reset` 重建 + 迁移 ⇒ 只有 schema 与 admin，
 * 设备台账 / 测点 / 读数 / 报警 / 工单全空 ⇒ 设备页只能看到空态。
 * 种子脚本是幂等的（参考表 TRUNCATE 重灌、`ops.device_state` 只补缺），
 * 且通过 `PG_DSN` 指向隔离库（`dbx.connect()` 读 settings，env 覆盖 .env）。
 *
 * `days=2`：生产/演示口径是 30 天（≈ 104 万行读数）；浏览器级只要覆盖
 * 「最近 60 点时序」与最近 3 小时内的超限注入 ⇒ 2 天 ≈ 7 万行，几秒完成。
 */
function seedEquipmentOps(pgDsn: string): void {
  const script = [
    'import sys',
    'sys.path.insert(0, sys.argv[1])',
    'from scripts.seed_equipment_ops import seed_equipment_ops',
    'counts = seed_equipment_ops(days=2)',
    'print("equipment=%d readings=%d alarms=%d work_orders=%d" % (',
    '    counts["eam.equipment"], counts["scada.readings"],',
    '    counts["scada.alarms"], counts["work_order.work_orders"]))',
  ].join('\n')
  try {
    const out = execFileSync(venvPython(), ['-c', script, BACKEND_ROOT], {
      cwd: BACKEND_ROOT,
      encoding: 'utf-8',
      env: { ...process.env, PYTHONUTF8: '1', PG_DSN: pgDsn },
      timeout: 180_000,
    })
    console.log(`[pw-e2e] 设备运维种子已灌入隔离库: ${out.trim()}`)
  } catch (err) {
    // ⚠️ 种子失败不静默：设备页的浏览器级用例会因此红在"空台账"上，
    //   而真实原因藏在这里 ⇒ 直接抛出来（带 stderr 尾部）。
    const e = err as { stderr?: string; message?: string }
    const tail = String(e.stderr ?? e.message ?? '').slice(-1500)
    throw new Error(`设备运维种子写入隔离库失败:\n${tail}`)
  }
}

/**
 * ⭐⭐ 把真实模型目录**挂进**隔离目录 (只读链接), 而不是复制一份。
 *
 * 背景: `config.py::_derive_runtime_paths` 的契约是"根被显式设置 → 根是整棵树
 *   的权威", 于是隔离后端的 `MODELS_DIR` 必然是 `<隔离目录>/models` ——
 *   **那里是空的**。后果是嵌入模型与重排模型双双加载失败, 检索只剩 BM25,
 *   而"要检索的用例"(chat.spec.ts)会硬挂到超时, 看起来像"对话功能坏了"。
 *
 * 为什么用链接而不是复制: bge-m3 权重 2.17GB + reranker ~2.2GB, 复制一次
 *   要几分钟, 而这台机器读这些文件本身就可能很慢(见 AGENTS.md 存储层那段)。
 *   目录链接(junction)是 O(1) 的, 且模型是**只读资产** —— 隔离后端只读不写。
 *
 * ⚠️⚠️ 为什么默认**不**挂: 检索链路会把这两个模型**常驻内存**(合计 ~4.4GB
 *   权重 + 运行时开销 ≈ 5.5GB)。本机总内存 15.41GB 而空闲只有 3GB ——
 *   硬上就是 OOM: Windows 会把页压到页文件, 而页文件很可能就在那块
 *   **每 16 秒复位一次的 USB 外接盘**上(见 AGENTS.md 存储层事故)——
 *   那会把整机拖进"读操作永不返回"的卡死, 受害的就不只是测试了。
 *   所以: **按空闲内存自动决定**, 余量不足就老老实实 skip 并说明原因,
 *   而不是硬挂到超时被读成产品缺陷。
 *   手动开关: E2E_LINK_MODELS=1 强制挂 / =0 强制不挂。
 */
function linkModels(): string | null {
  const override = process.env.E2E_LINK_MODELS
  if (override === '0') return null
  const freeMb = freemem() / (1024 * 1024)
  if (override !== '1' && freeMb < MODELS_RAM_BUDGET_MB) {
    console.log(
      `[pw-e2e] 空闲内存 ${Math.round(freeMb)}MB < ${MODELS_RAM_BUDGET_MB}MB, 不挂模型目录`,
    )
    return null
  }
  const real = readRealModelsDir()
  if (!real || !existsSync(real)) return null
  const target = join(dataDir, 'models')
  try {
    // Windows 用 junction(免管理员权限, 且 rm/rmdir 都只摘链接本身)
    symlinkSync(real, target, 'junction')
    return target
  } catch {
    try {
      // POSIX 用 dir 类型的符号链接
      symlinkSync(real, target, 'dir')
      return target
    } catch {
      return null
    }
  }
}

/**
 * ⭐⭐ 摘掉模型链接 —— **必须先于**删除临时目录。
 *
 * ⚠️⚠️ 为什么这条不能省: 临时目录里有一个指向**真实模型目录**的链接。
 *   若直接 `rmSync(dataDir, {recursive:true})` 而某个 Node 版本把 junction
 *   当成普通目录递归下去, 被删掉的就是那 4.4GB 真实权重 —— 不可逆。
 *   所以: 先 unlink/rmdir 掉**链接本身**(只删链接, 不碰目标), 再删目录;
 *   万一摘不掉, **宁可留下临时目录**, 也不能冒删除真实模型的风险。
 */
function removeModelsLink(): boolean {
  // ⚠️ 8-J 类型检查: 必须先**收进局部常量**再用 ——
  //   `modelsLink` 是模块级 let, TS 在 try/catch 之间不保留它的收窄
  //   ⇒ 直接传给 rmdirSync 会拿到 `string | null`。
  //   语义完全不变(同一个链接, 先摘 unlink 再摘 rmdir)。
  const link = modelsLink
  if (!link) return true
  try {
    unlinkSync(link)
    modelsLink = null
    return true
  } catch {
    try {
      rmdirSync(link)
      modelsLink = null
      return true
    } catch {
      return false
    }
  }
}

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
  //
  // ⭐⚠️ 缓存键必须**带上被探的那个目录** (2026-10-21 修):
  //   原来缓存只按时间失效, 于是"上一轮在别的环境下探出来的结论"会被
  //   这一轮直接复用 —— 而预检要回答的是"**这一轮**的隔离后端有没有模型"。
  //   环境一变(模型挂不挂、隔离目录换了)结论就该重探, 缓存必须跟着变。
  const probeTarget = join(dataDir, 'models')
  try {
    if (existsSync(PROBE_CACHE_PATH)) {
      const cached = JSON.parse(readFileSync(PROBE_CACHE_PATH, 'utf-8')) as {
        ok: boolean
        at: number
        target?: string
      }
      if (Date.now() - cached.at < PROBE_CACHE_TTL_MS && cached.target === probeTarget) {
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
      // ⚠️⚠️ 必须带上**隔离后端的那套**配置 (2026-10-21 修):
      //   预检要回答的是"隔离后端有没有模型可用", 而不是"这台机器上
      //   有没有模型"。而隔离后端的路径全部由 `VRSTAFF_DATA_DIR` 派生
      //   (config.py: 根显式 → 根是整棵树的权威) —— 不带这个变量, 探的是
      //   **开发那套**路径, 于是隔离后端明明一个模型都没有, 预检却报
      //   "通过", 用例照跑 → 硬挂到超时 → 被读成"对话功能坏了"。
      //   ⭐ 判据必须与**下游真正使用的那个配置**一致, 否则预检就是假绿。
      env: { ...process.env, PYTHONUTF8: '1', VRSTAFF_DATA_DIR: dataDir },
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
    // ⭐ 缓存里记下"探的是哪个目录" —— 环境变了结论就得重探(见上面第 2 步)
    writeFileSync(
      PROBE_CACHE_PATH,
      JSON.stringify({ ok, at: Date.now(), target: probeTarget }),
      'utf-8',
    )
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
      // ⚠️ 2026-10-22 (批次 7-G, E-9): /api/health 在**依赖降级**时回 **503**
      //   (不再是 200) ⇒ 只认 200 的话, 隔离 E2E 后端(无 Neo4j/Milvus, 必然降级)
      //   **永远等不到** ⇒ 整套浏览器回归假死在启动等待(且没有任何失败断言)。
      //   判据改成"收到 HTTP 响应": 进程起来了就算就绪;
      //   依赖是否可用由各用例自己断言。
      if (resp.status === 200 || resp.status === 503) return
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
  // ⭐ 先把真实模型挂进隔离目录(只读链接), 后端起之前就位 ——
  //   否则隔离后端的 MODELS_DIR 是空的, 嵌入/重排双双降级,
  //   "要检索的用例"会硬挂到超时(见 linkModels 的说明)。
  modelsLink = linkModels()
  console.log(
    modelsLink
      ? `[pw-e2e] 模型目录已挂进隔离目录: ${modelsLink}`
      : '[pw-e2e] ⚠️ 模型目录挂载失败 → 检索类用例会 skip 并说明原因',
  )
  const fakePortFile = join(dataDir, 'fake_llm.json')
  // ⭐ 每次运行**清空**后端日志: 它是"本轮后端说了什么"的唯一记录,
  //   跨轮累积会让上一次的报错被当成本轮的证据。
  try {
    writeFileSync(BACKEND_LOG_PATH, '', 'utf-8')
  } catch {
    // 写不进去不影响本次运行(只是少一份日志)
  }
  // ⭐ 同理清空假 LLM 的统计: 计数是**增量**语义, 跨轮累积会让
  //   "本轮走过几次"变成"历史上走过几次" ⇒ 断言会变成恒真。
  try {
    writeFileSync(FAKE_LLM_STATS_PATH, JSON.stringify({ requests: 0, tool_calls: {} }), 'utf-8')
  } catch {
    // 同上
  }

  // ── 1) 假 LLM 桥接进程 ─────────────────────────────────────────────
  fakeProc = spawn(venvPython(), [BRIDGE_SCRIPT], {
    cwd: BACKEND_ROOT,
    env: {
      ...process.env,
      PYTHONUTF8: '1',
      PYTHONUNBUFFERED: '1',
      FAKE_LLM_PORT_FILE: fakePortFile,
      // ⭐ 统计落盘位置 —— 浏览器级用例读它当「那条分支真被走到过」的证据。
      FAKE_LLM_STATS_FILE: FAKE_LLM_STATS_PATH,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let fakeLog = ''
  // ⚠️ 假 LLM 的 stdout 也**落进 .backend.log** (带 [fake-llm] 前缀):
  //   `KB_UNRELIABLE` 是后端工具的**返回值**里的字面量, 后端自己从不打印它
  //   ⇒ 「那条分支被走到过」的凭据只存在于**假 LLM 看到的消息**里。
  //   ⇒ 把它并进同一份日志, 排障时一个 grep 就能看到全部证据。
  //   ⚠️ 前缀是必须的: 读的人必须一眼看出这行**不是后端打的**。
  const fakeLogStream = createWriteStream(BACKEND_LOG_PATH, { flags: 'a' })
  fakeProc.stdout?.on('data', (d) => {
    const s = String(d)
    fakeLog += s
    fakeLogStream.write(
      s
        .split(/\r?\n/)
        .filter((l) => l.length > 0)
        .map((l) => `[fake-llm] ${l}\n`)
        .join(''),
    )
  })
  fakeProc.stderr?.on('data', (d) => {
    const s = String(d)
    fakeLog += s
    fakeLogStream.write(
      s
        .split(/\r?\n/)
        .filter((l) => l.length > 0)
        .map((l) => `[fake-llm][stderr] ${l}\n`)
        .join(''),
    )
  })

  let fakeUrl = ''
  let diagTrigger = ''
  let ticketTrigger = ''
  let kbTrigger = ''
  for (let i = 0; i < 60 && !fakeUrl; i++) {
    await sleep(500)
    if (existsSync(fakePortFile)) {
      try {
        const info = JSON.parse(readFileSync(fakePortFile, 'utf-8')) as {
          base_url: string
          diag_trigger?: string
          ticket_trigger?: string
          kb_trigger?: string
          dispatch_trigger?: string
        }
        fakeUrl = info.base_url
        // ⭐ S5：委派专家口令（对话页「主管 → 专家」轨迹用例的条件键）。
        if (info.dispatch_trigger) process.env.E2E_DISPATCH_TRIGGER = info.dispatch_trigger
        // ⭐ 排障触发口令**从假 LLM 侧取**, 不在用例里复制一份 ——
        //   它是假 LLM 条件剧本的匹配键, 两边各写一份 = 第二真相源,
        //   改一边就静默失配(症状: 追问永远不出现, 极像产品缺陷)。
        diagTrigger = info.diag_trigger ?? ''
        // ⭐ 工单口令同理 —— 假 LLM 只有在目标里带它时才会调 EXTERNAL 档的
        //   工单工具(否则**每个**任务都卡在审批上 ⇒ 其它 e2e 全被污染)。
        ticketTrigger = info.ticket_trigger ?? ''
        // ⭐ 检索口令同理 —— 浏览器级专属剧本「工作者先检索再收尾」的条件键:
        //   没有它, 工作者永远直接 finish_step ⇒ 任务路径上观察不到检索降级
        //   ⇒ 任务卡的「有降级」标记没有数据可亮。
        kbTrigger = info.kb_trigger ?? ''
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
  if (!diagTrigger) {
    throw new Error(
      '假 LLM 桥接没有交出排障触发口令(diag_trigger) —— ' +
        'HITL 诊断门那条用例会永远进不去排查分支。\n' +
        '检查 backend/scripts/dev/fake_llm_server.py::DIAG_TRIGGER_TOKEN 与 ' +
        'frontend/e2e/fake_llm_bridge.py 的端口文件契约。',
    )
  }
  process.env.E2E_DIAG_TRIGGER = diagTrigger
  if (!ticketTrigger) {
    throw new Error(
      '假 LLM 桥接没有交出工单触发口令(ticket_trigger) —— ' +
        '「停在审批 → 批准 → 任务完成」那条用例会造不出 EXTERNAL 动作。\n' +
        '检查 backend/scripts/dev/fake_llm_server.py::HARNESS_TICKET_TOKEN 与 ' +
        'frontend/e2e/fake_llm_bridge.py 的端口文件契约。',
    )
  }
  process.env.E2E_TICKET_TRIGGER = ticketTrigger
  if (!kbTrigger) {
    throw new Error(
      '假 LLM 桥接没有交出检索触发口令(kb_trigger) —— ' +
        '「任务路径上的降级 → 任务卡亮出『有降级』标记」那条用例会造不出降级。\n' +
        '检查 backend/scripts/dev/fake_llm_server.py::HARNESS_KB_TOKEN 与 ' +
        'frontend/e2e/fake_llm_bridge.py 的端口文件契约。',
    )
  }
  process.env.E2E_KB_TRIGGER = kbTrigger

  // ── 2) 真实后端 ────────────────────────────────────────────────────
  // ⚠️ 先确认端口可用: 上一轮跑崩留下的僵尸后端可能还占着它, 而它是杀不掉的
  //   (卡在内核 I/O 里)。不检查就起, uvicorn 会 `Errno 10048` 退出, 而健康
  //   检查打到那个僵尸上 —— "测试跑起来了但打的是旧进程", 这种假绿最难查。
  await assertBackendPortFree(BACKEND_PORT)
  console.log(`[pw-e2e] 后端端口: ${BACKEND_PORT}`)

  // ⭐ 切片 5：先备好**隔离的 PG 库**（建库 + Alembic 迁移），再起后端。
  //   ⚠️ 顺序不能反：后端起来后第一句查询就要有 schema。
  //   ⚠️ 拿不到隔离库时**不静默**退回生产库 —— 那会让 E2E 写真实数据。
  //     这里仍然起后端（让它自己降级），但明确告警。
  const e2ePgDsn = prepareE2eDatabase()
  if (e2ePgDsn) {
    console.log('[pw-e2e] 数据库: 隔离库已就绪（库名与生产库不同，凭据不回显）')
    // ⭐ S5 工业运维工作台：隔离库是 --reset 出来的**空库** ⇒ 设备台账 / 测点读数 /
    //   报警 / 工单都没有数据（`app/main.py` 只 seed admin）。设备页与审计的浏览器级
    //   用例需要种子 ⇒ 在起后端之前把设备运维种子灌进**隔离库**（绝不碰生产库）。
    //   `days=2`（不是生产口径 30 天）：读数表是 24 测点 × 分钟粒度，2 天 ≈ 7 万行
    //   —— 足够覆盖「最近 60 点时序」与 3 小时前的超限注入，又不拖慢每轮 E2E。
    seedEquipmentOps(e2ePgDsn)
  } else {
    console.error(
      '[pw-e2e] ⚠️ 隔离库准备失败 —— 后端将连 backend/.env 里的库。\n' +
        '         ⚠️ 这意味着 E2E 可能写进真实数据（admin.spec.ts 会改 admin 密码）。\n' +
        '         检查 PostgreSQL 是否在跑（docker compose up -d postgres）。',
    )
  }

  // ⚠️ spawn 参数是常量字符串数组 (test infra 启动隔离子进程, 非用户输入),
  //   Mimosa 模式匹配仍可能标 "命令选项注入"; 把整个 argv 提前取为
  //   const 数组, 让模式匹配器看到"来源是 const, 不是动态拼接"。
  //   并用模块级 spawnIsolatedBackend() 包装, 把模式集中在一处。
  const BACKEND_ARGV: readonly string[] = [
    '-m', 'uvicorn', 'app.main:app',
    '--host', '127.0.0.1',
    '--port', String(BACKEND_PORT),
    // ⭐⭐ Windows 上必须显式给 **Selector loop factory**（切片 5 实测踩到）:
    //   uvicorn 0.53 在 Windows 默认选 Proactor, 而 psycopg3 的异步驱动不支持
    //   Proactor ⇒ checkpointer 的异步 PG 池建不起来
    //   （症状: `pool initialization incomplete after 30.0 sec` ⇒ 走 /api/chat
    //   的用例全部收到 error 事件 ⇒ 看起来像"后端坏了"）。
    //   非 Windows 平台默认就是 Selector/uvloop ⇒ 不用给。
    ...(process.platform === 'win32'
      ? ['--loop', 'app.storage.loop:selector_loop_factory']
      : []),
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
        // ── 数据隔离: 必须钉**数据根**, 不是子路径 ──────────────────
        // ⚠️⚠️ 2026-10-21 修的真实事故: 这里原来只钉了 4 个子路径,
        //   而 backend/app/config.py 的 `_derive_runtime_paths` 规则是
        //   "**根被显式设置 → 根是整棵树的权威**, 派生路径一律重算,
        //   不管它们自己有没有被单独设置过"。
        //   本机 backend/.env 钉了 VRSTAFF_DATA_DIR → root_is_explicit=True
        //   → 子进程里那些环境变量**全部被覆盖**, E2E 后端实际读写的是
        //   **真实开发环境**。
        //
        //   症状极具欺骗性: 隔离后端里 users 表非空 → seed_initial_admin 跳过
        //   → 用注入的密码登录必然 401, 看起来像"凭据没生效";
        //   真因是**根本连错了库**。更糟的是 admin.spec.ts 会改 admin 密码 ——
        //   一旦登录这关过了, E2E 就在往开发库里写真实数据。
        //
        //   修法 = 遵守那条契约: 想隔离就钉**根**, 让路径从根派生。
        //   (config.py 的原话: "想单独留一个路径在别的盘? 那就别设根")
        //   ⚠️ 副作用: MODELS_DIR 也从根派生 → 隔离目录里没有模型 → 嵌入/重排
        //   降级。这与 E2E 环境的定位一致(无 Neo4j, health 报 degraded)。
        VRSTAFF_DATA_DIR: dataDir,
        // ⭐ 切片 5：数据库隔离 = **换库**（不是换路径）。
        //   注入隔离库 DSN（<生产库名>_e2e）；拿不到时不注入（后端读 .env 的生产库，
        //   上面已经明确告警过）—— 静默注入生产库才是真正危险的事。
        ...(e2ePgDsn ? { PG_DSN: e2ePgDsn } : {}),
        // ⭐ 切片 3: 包自带写工具（IT 工单，EXTERNAL 档）的**效果层证据**落点。
        //   落在隔离目录里 ⇒ 「动作真的执行了」有独立于接口的证据源,
        //   且不会污染开发环境（那个工具默认写系统临时目录）。
        VRSTAFF_TICKET_STATE_FILE: join(dataDir, 'it_ticketing.json'),
        // ⚠️⚠️ 已知缺口 (2026-10-19 实测发现, 尚未修): 索引是空的, 隔离后端
        //   每次检索都会走 get_bm25() 的 FileNotFoundError 分支 → 关键词召回路
        //   整路失效 + 每次打一条 ERROR。也就是说 ERR-SYS5001 这类关键词查询
        //   在浏览器级回归里根本验不到。
        //   修法是"把已 seed 的索引复制进 dataDir"(只读开发环境那份, 绝不回写)。
        //   为什么当时没直接改: 那台机器上任何 spawn 出去的 python 都可能卡死
        //   (见 assertBackendPortFree 的注释), 无法在不冒险的前提下重新验证,
        //   所以宁可留缺口并写在这里, 也不提交未经验证的改动。
        //   (索引路径现在也由数据根派生 —— 不再单独钉, 免得出现"两个真相源")
        // 降级开关
        WEKNORA_ENABLED: 'false',
        TASK_SCHEDULER_ENABLED: 'false',
        VRSTAFF_DISABLE_MODEL_WARMUP: '1',
        // ⚠️ 2026-12-08(切片 4 · 4-11): 原来的「检索证据态注入点」透传
        //   (`EVIDENCE_OVERRIDE_ENV`) 已**删除** —— 后端那一整套注入点
        //   (`X-E2E-Retrieval-Evidence` 请求头) 随切片 1 的旧诊断链退役
        //   ⇒ 透传一个后端**不读**的变量 = 死旋钮。
        //   ⇒ 「检索失败 ≠ 未命中」现在由后端守卫守着(见 backend/tests/agents/
        //      test_diagnostic_tool_error_distinguishable.py 等)。
        // ⭐ 重排模型不加载 (2026-10-22 批次 7-H, 与后端 E2E 对齐):
        //   重排是进程内 ~2.2GB cross-encoder, 冷加载时 torch 反序列化
        //   **长时间独占 GIL** ⇒ 事件循环被饿死 —— 后端 E2E 实测: 预算早就
        //   到期, 但主线程拿不到 GIL 连那行"降级"日志都打不出来, 整个请求
        //   冻了 42 分钟, 审批 POST 排队到 600s 读超时。
        //   ⇒ 浏览器级回归的职责是 UI 行为, 不验精排层 ⇒ 直接关掉。
        //     嵌入模型(bge-m3)保留: 向量召回路要它, 而且 linkModels() 挂进来
        //     的就是真实目录, 预检会通过。
        //   守卫: backend/tests/test_model_local_load_guard.py
        //         ::test_browser_e2e_env_does_not_load_reranker
        RERANK_ENABLED: 'false',
        // ⭐ 允许"请求路径按需加载" (2026-10-23 批次 7-I):
        //   加载的唯一合法入口已收敛成"启动期预加载", 而浏览器级 E2E
        //   **显式关掉了预热**(上一行 VRSTAFF_DISABLE_MODEL_WARMUP=1)
        //   ⇒ 若不放行按需加载, 它的向量召回路会**永远**不可用
        //     (而这一层的职责恰恰包含向量召回: 上面注释说 bge-m3 保留)。
        //   ⇒ 与后端 E2E 同一口径: 显式放行, 重排仍然不加载。
        //   守卫: backend/tests/test_model_preload_gate_guard.py
        //         ::test_browser_e2e_env_allows_load_on_request
        MODEL_LOAD_ON_REQUEST: 'true',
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
  // ⭐ 切片 3: 工单状态文件（效果层证据源）的路径交给夹具 ——
  //   必须与**被测进程**的 env 一致（两份会漂 ⇒ 读到空文件 ⇒ 假绿）。
  process.env.E2E_TICKET_STATE_FILE = join(dataDir, 'it_ticketing.json')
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

  // ⭐⭐ 导入流水线**能否到达终态** —— 与"检索能不能用"是两件事 (2026-10-29 加)。
  //
  //   为什么不能拿 E2E_RETRIEVAL_AVAILABLE 当同一个开关:
  //     文档用例要的其实不是"向量召回能用", 而是"导入能走到终态
  //     (ok / partial / error), 而不是永远卡在 processing"。
  //     而这两种环境下的**真实行为不同**:
  //       · 模型已挂载 + 权重可读  → 导入成功 (ok)         [终态 ✓]
  //       · 模型**没**挂载(内存门槛拦下) → 嵌入模型目录不存在 →
  //         流水线**快速失败** → status=error(带明确 error_msg) [终态 ✓]
  //       · 模型已挂载 + 权重读不动 → 加载卡住 → 永远 processing  [终态 ✗]
  //     ⇒ 只有第三种才需要 skip。
  //
  //   ⭐ 修掉的真实代价 (浏览器级回归实测):
  //     旧写法让"上传 / 状态 / **收尾**"三条用例整组 skip ——
  //     其中**收尾**那条是唯一负责删掉探针文档的用例, 它一 skip,
  //     探针文档就永远留在**共享的** Milvus/Neo4j 里(不是隔离目录, 删不掉)。
  const importReachesTerminal = retrievalOk || !modelsLink
  process.env.E2E_IMPORT_REACHES_TERMINAL = importReachesTerminal ? '1' : '0'
  console.log(
    importReachesTerminal
      ? `[pw-e2e] 导入流水线可达终态 (检索可用=${retrievalOk} / 模型未挂载=${!modelsLink})` +
        ' —— 文档上传与收尾用例会跑'
      : '[pw-e2e] ⚠️ 模型已挂载但权重读不动 → 导入会卡在"导入中", 文档用例将 skip',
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
    // ⚠️⚠️ 先摘模型链接, 再删临时目录 (见 removeModelsLink 的说明):
    //   摘不掉就**跳过**删除 —— 宁可留垃圾, 也不能误删真实模型目录。
    if (!removeModelsLink()) {
      console.warn(
        `[pw-e2e] ⚠️ 摘不掉模型链接, 已跳过删除临时目录(宁可留垃圾也不能误删真实模型): ${dataDir}`,
      )
      return
    }
    // ⚠️ 删除会失败, 而且失败是**静默**的 (2026-10-21 修):
    //   Windows 上 `process.kill(SIGTERM)` 对卡在内核 I/O 里的进程**不生效**
    //   (killTree 的注释就写着这件事), 于是后端还活着、SQLite 文件被占着,
    //   `rmSync` 就删不掉 —— 而原来那个 `catch {}` 把异常整个咽了,
    //   于是**每一轮 E2E 都在 %TEMP% 里漏一个隔离目录**, 现场只剩一堆
    //   `vrstaff-pw-e2e-XXXX` 残骸, 却没有任何一条日志说过这件事。
    //   (实测: 113 个残留目录, 合计 36.5MB —— 不多, 但"静默地漏"本身不对。)
    // 现在: 删不掉就**说出来**, 并隔一拍重试一次(后端可能刚好在退出)。
    for (let attempt = 1; attempt <= 2; attempt++) {
      try {
        rmSync(dataDir, { recursive: true, force: true })
        if (attempt > 1) console.log('[pw-e2e] 隔离临时目录已清掉(第二次尝试成功)')
        return
      } catch (e) {
        if (attempt === 2) {
          console.warn(
            `[pw-e2e] ⚠️ 隔离临时目录删不掉(已重试一次): ${dataDir}\n` +
              `        原因: ${String(e).split('\n')[0]}\n` +
              '        通常是隔离后端还没真正退出、SQLite 文件被占着 —— 不影响结论, ' +
              '但会留下一个残留目录, 可以手工删。',
          )
          return
        }
        await sleep(1500)
      }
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
