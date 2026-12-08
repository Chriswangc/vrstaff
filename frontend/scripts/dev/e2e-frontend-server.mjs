/**
 * ============================================================
 * 浏览器级回归的**前端 server 启动器**（Playwright `webServer` 用）
 * ============================================================
 *
 * 为什么要有这个壳（2026-12-08 实测踩到）：
 *   Playwright 的 `webServer.reuseExistingServer: true`（本地默认）意味着
 *   「端口上已经有东西 ⇒ 就不起自己的，直接用那个」。
 *   ⇒ 上一轮跑剩的**孤儿 vite** 会被下一轮**复用**，随后它被上一轮的
 *      清理逻辑杀掉 ⇒ **本轮就没有前端了** ⇒ 所有用例卡在页面加载上，
 *      症状是「整轮莫名其妙地慢/挂」，而**一条断言都没跑**。
 *   ⚠️ 这属于本项目最怕的那一类事故：「**验证打在了别人的服务上**」
 *      （AGENTS.md 记的「旧进程」事故源）—— 只不过这次是**前端**那一侧。
 *
 * 这个壳做两件事：
 *   ① **先清场**：把占用 E2E 前端端口的**陈旧进程**杀掉
 *      （这个端口是 e2e 专用端口 ⇒ 杀它不会碰到开发用的 5173）；
 *   ② 再起 vite（`--strictPort` 保留：端口真被占时**响亮地失败**，
 *      而不是退化成「换个端口接着跑」⇒ 那会把验证打到另一个服务上）。
 *
 * ⚠️ 与 `webServer.reuseExistingServer` 的关系：**必须**配合
 *   `reuseExistingServer: false` 使用 —— 否则端口被占时 Playwright
 *   **根本不会执行这条命令** ⇒ 清场逻辑也就不会被触发（那就退回老毛病）。
 *
 * 退出码：vite 的退出码（信号终止 ⇒ 128+signal）。
 * ============================================================
 */

import { execFileSync, spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const __dirname = dirname(fileURLToPath(import.meta.url))
/** frontend/ 目录（本文件在 frontend/scripts/dev/ 下） */
const FRONTEND_ROOT = resolve(__dirname, '..', '..')
const VITE_BIN = resolve(FRONTEND_ROOT, 'node_modules', 'vite', 'bin', 'vite.js')

const PORT = Number(process.env.E2E_FRONTEND_PORT || 13100)

/**
 * 找出**真正在监听**端口的进程 pid。
 *
 * ⚠️⚠️⚠️ 2026-12-08 切片 4 · 4-15 实测挖到并修掉的**真缺陷**:
 *   原来的正则 `^\s*TCP\s+\S+:PORT\s+\S+\s+\S+\s+(\d+)\s*$` 会把
 *   **TIME_WAIT** 的 socket 行也匹配进来（netstat -ano 的第 4 列是状态，
 *   `\S+` 把 TIME_WAIT / ESTABLISHED / SYN_RCVD 全放行；pid 那一列是 0）。
 *   ⇒ 刚跑完一轮的机器上，13100 上全是 TIME_WAIT ⇒ 壳认为「端口被占用」
 *   ⇒ 去 `taskkill /PID 0 /F`（**pid 0 不是有效目标**，而且这条命令很危险）
 *   ⇒ 3 次尝试都失败 ⇒ 壳**响亮地放弃启动** ⇒ **本轮没有前端**
 *   ⇒ 整轮用例全红在 `page.goto`（ERR_CONNECTION_REFUSED）。
 *   ⚠️ 症状极具欺骗性: 看起来像"整轮环境坏了"，而真因是**清场逻辑自己**
 *   把「连接已关闭的残骸」误判成「有人在服务」。
 *
 * ⇒ 修法: **只认 LISTENING**（那才是"有人在这个端口上服务"），
 *   并且**永不对 pid 0 下手**（pid 0 不是进程）。
 *
 * @returns {string[]}
 */
function pidsOnPort(port) {
  if (process.platform === 'win32') {
    let out = ''
    try {
      out = execFileSync('netstat', ['-ano'], { encoding: 'utf8' })
    } catch {
      return []
    }
    const pids = new Set()
    // ⚠️ 第 4 列必须是 LISTENING —— TIME_WAIT/ESTABLISHED 不是"占用者"。
    const re = new RegExp(`^\\s*TCP\\s+\\S+:${port}\\s+\\S+\\s+LISTENING\\s+(\\d+)\\s*$`)
    for (const line of out.split(/\r?\n/)) {
      const m = line.match(re)
      // ⚠️ pid 0 不是进程（TIME_WAIT 行就是 0）⇒ 绝不能拿它去 taskkill。
      if (m && m[1] !== '0') pids.add(m[1])
    }
    return [...pids]
  }
  try {
    const out = execFileSync('lsof', ['-ti', `tcp:${port}`], { encoding: 'utf8' })
    return out.split(/\r?\n/).filter((p) => p && p !== '0')
  } catch {
    return []
  }
}

/** 杀进程（不抛：杀不掉就留给 vite 去**响亮地失败**）。 */
function killPid(pid) {
  try {
    if (process.platform === 'win32') {
      execFileSync('taskkill', ['/PID', String(pid), '/F'], { stdio: 'ignore' })
    } else {
      process.kill(Number(pid), 'SIGKILL')
    }
    console.log(`[e2e-frontend] 已清掉占用 ${PORT} 的陈旧进程 pid=${pid}`)
  } catch (e) {
    console.warn(`[e2e-frontend] 清场失败 pid=${pid}: ${e?.message ?? e}`)
  }
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms))
}

async function main() {
  // ── ① 清场：把占用端口的陈旧进程干掉（最多试 3 轮） ──────────────
  for (let attempt = 0; attempt < 3; attempt++) {
    const pids = pidsOnPort(PORT)
    if (pids.length === 0) break
    for (const pid of pids) killPid(pid)
    await sleep(500)
  }
  const left = pidsOnPort(PORT)
  if (left.length > 0) {
    console.error(
      `[e2e-frontend] 端口 ${PORT} 仍被**监听**（pid=${left.join(',')}）⇒ 放弃启动。` +
        '⚠️ 这是**响亮地失败**，不是换个端口接着跑 —— 那样会把验证打到别的服务上。',
    )
    process.exit(1)
  }

  // ── ② 起 vite（自己的进程 ⇒ 退出时必然被收掉，不会留孤儿） ─────────
  const child = spawn(
    process.execPath,
    [VITE_BIN, '--port', String(PORT), '--strictPort'],
    { cwd: FRONTEND_ROOT, stdio: 'inherit', env: process.env },
  )
  const forward = (signal) => {
    try {
      child.kill(signal)
    } catch {
      /* 已经退了 */
    }
  }
  process.on('SIGINT', () => forward('SIGINT'))
  process.on('SIGTERM', () => forward('SIGTERM'))
  child.on('exit', (code, signal) => {
    process.exit(signal ? 128 + (process.platform === 'win32' ? 0 : 1) : (code ?? 0))
  })
}

main().catch((e) => {
  console.error('[e2e-frontend] 启动失败:', e)
  process.exit(1)
})
