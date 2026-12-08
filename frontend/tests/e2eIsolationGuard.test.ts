/**
 * ============================================================
 * e2eIsolationGuard.test.ts — 浏览器级回归的**隔离纪律**守卫
 * ============================================================
 *
 * 事故（2026-12-08 切片 4 · 4-14 实测挖到）:
 *   Playwright 的 `webServer.reuseExistingServer`（本地默认 `true`）意味着
 *   「端口上已经有东西 ⇒ 就不起自己的，直接用那个」。
 *   ⇒ 上一轮跑剩的**孤儿 vite** 会被下一轮**复用**，随后它被上一轮的清理杀掉
 *      ⇒ **本轮就没有前端了** ⇒ 整轮用例卡在页面加载上，**一条断言都没跑**，
 *         而日志里只有"慢" ⇒ 症状完全指错方向（看起来像"这轮特别慢"）。
 *   ⚠️ 这属于本项目最怕的那一类事故：「**验证打在了别人的服务上**」
 *      （AGENTS.md 记的"旧进程"事故源）—— 只不过这次是**前端**那一侧。
 *   ⇒ 处置: `webServer.command` 改走**清场壳**
 *      （`scripts/dev/e2e-frontend-server.mjs`：先杀掉占用端口的陈旧进程，
 *      再起自己的 vite），并把 `reuseExistingServer` 钉成 **false**
 *      —— 否则端口被占时 Playwright **根本不会执行那条命令**，清场也就不会发生。
 *
 * ⭐⭐ 这条守卫守的是**性质**，不是「配置文件长这样」:
 *   R1 浏览器级跑起来时，前端必须是**本轮自己的**服务端
 *      ⇒ `reuseExistingServer` 必须是 `false`（复用来源不明的旧服务 = 上面那场事故）
 *   R2 起前端的命令必须走**清场壳**（壳里会杀掉占用端口的陈旧进程）
 *   R3 壳必须用 `--strictPort`（端口真被占时**响亮地失败**；
 *      退化成"换个端口接着跑"会把验证打到另一个服务上 ⇒ 同族事故）
 *   R4 后端侧的老纪律不许被删（`assertBackendPortFree`）⇒ **两个端口口径一致**
 *   R5 ⭐ **反向自检**：判据本体必须还认得出一份**坏配置**
 *      （否则 R1/R2 可能因为判据没生效而**恒绿** = 守卫成了装饰）
 *
 * ⚠️ R1/R2 用的是**真的配置对象**（import 进来读字段），不是"文本里有没有那串字"
 *   —— 文本断言只能证明文本没变，证明不了配置真的生效。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import config from '../playwright.config'

const ROOT = join(__dirname, '..')
const LAUNCHER = join(ROOT, 'scripts', 'dev', 'e2e-frontend-server.mjs')
const GLOBAL_SETUP = join(ROOT, 'e2e', 'globalSetup.ts')

/** webServer 的最小形状 —— 反向自检要拿**合成的坏配置**喂它。 */
interface WebServerLike {
  reuseExistingServer?: boolean
  command?: string
}

/**
 * 判据本体（可独立喂合成对象 ⇒ 才有反向自检）。
 * @returns 违规项列表（空 = 合规）
 */
export function isolationViolations(ws: WebServerLike | undefined): string[] {
  const out: string[] = []
  if (!ws) return ['webServer 缺失 —— 浏览器级没有前端可打']
  if (ws.reuseExistingServer !== false) {
    out.push(
      `reuseExistingServer 必须是 false（当前是 ${String(ws.reuseExistingServer)}）—— ` +
        'true 会复用「端口上已有的那个服务」⇒ 可能是上一轮的孤儿进程 ⇒ ' +
        '它一死，本轮就没有前端了 ⇒ 整轮静默挂死（2026-12-08 实测）',
    )
  }
  if (!/e2e-frontend-server\.mjs/.test(ws.command ?? '')) {
    out.push(
      `webServer.command 必须走清场壳 scripts/dev/e2e-frontend-server.mjs（当前是 ${
        ws.command ?? '(空)'
      }）—— 直接调 vite 就没有「杀掉占用端口的陈旧进程」这一步`,
    )
  }
  return out
}

describe('⭐⭐ 浏览器级回归的隔离纪律 (4-14)', () => {
  it('R1+R2 前端必须是本轮自己的服务端（不许复用来源不明的旧服务）', () => {
    const ws = (config as { webServer?: WebServerLike }).webServer
    expect(
      isolationViolations(ws),
      '浏览器级回归的配置违反了隔离纪律 ⇒ 详见断言文案',
    ).toEqual([])
  })

  it('R3 清场壳必须杀掉占用端口的陈旧进程, 且用 --strictPort 起 vite', () => {
    expect(
      existsSync(LAUNCHER),
      '清场壳 scripts/dev/e2e-frontend-server.mjs 不见了 ⇒ 前端端口又没人守了',
    ).toBe(true)
    const src = readFileSync(LAUNCHER, 'utf-8')
    expect(
      src,
      '清场壳里没有 Windows 的杀进程逻辑（taskkill）⇒ Windows 上清场不发生',
    ).toContain('taskkill')
    expect(
      src,
      '清场壳里没有 POSIX 的杀进程逻辑（process.kill）⇒ 非 Windows 上清场不发生',
    ).toContain('process.kill')
    expect(
      src,
      '清场壳里没有「找出占用端口的进程」的逻辑（netstat / lsof）',
    ).toMatch(/netstat|lsof/)
    expect(
      src,
      '清场壳必须用 --strictPort ⇒ 端口真被占时要**响亮地失败**，而不是换个端口接着跑',
    ).toContain('--strictPort')
    // ⭐⭐⭐ 2026-12-08 切片 4 · 4-15 补：**端口占用的判据必须只认 LISTENING**。
    //   实测挖到的真缺陷（§2.48）：清场壳原来用 `\S+` 匹配 netstat 的**状态列**
    //   ⇒ TIME_WAIT 的 socket 行也被算成"占用者"（pid 还是 0）
    //   ⇒ 去 `taskkill /PID 0 /F` ⇒ 失败 ⇒ 壳**放弃启动**
    //   ⇒ **本轮没有前端** ⇒ 整轮用例全红在 page.goto（ERR_CONNECTION_REFUSED）。
    //   ⚠️ 这条判据写成"必须出现 LISTENING 字样"**不够** —— 那只能证明文本在，
    //   证明不了它**真的在过滤** ⇒ 所以 R6 另配**反向自检**。
    expect(
      src,
      '清场壳的端口占用判据必须**只认 LISTENING** ⇒ ' +
        'TIME_WAIT / ESTABLISHED 的 socket 不是"有人在服务"（2026-12-08 实测：' +
        '把残骸当占用者 ⇒ taskkill pid 0 ⇒ 壳放弃启动 ⇒ 整轮没有前端）',
    ).toContain('LISTENING')
  })

  it('R6 ⭐⭐⭐ 端口占用判据必须只认 LISTENING, 且永不对 pid 0 下手', () => {
    const src = readFileSync(LAUNCHER, 'utf-8')
    // ⚠️ 钉**代码形态**而不是「有没有某个字符串」——
    //   "文件里有 LISTENING" 只能证明文本在，证明不了它**真的在过滤**。
    const m = src.match(/const\s+re\s*=\s*new RegExp\(([^)]*)\)/)
    expect(
      m,
      '清场壳里找不到构造 netstat 正则的那行 ⇒ 端口判据被改了形态（或被摘了）',
    ).toBeTruthy()
    const reSrc = m![1]
    expect(
      reSrc,
      'netstat 的正则没有把状态列钉成 LISTENING ⇒ TIME_WAIT 的残骸会被当成占用者',
    ).toContain('LISTENING')
    // ⭐ pid 0 不是进程（TIME_WAIT 行就是 0）⇒ 绝不能拿它去 taskkill。
    // ⚠️⚠️ 判据必须钉**「把 pid 加进集合」的那一行**，不能只查文件里有没有
    //   `!== '0'` 这种字样 —— POSIX 分支里也有一处 ⇒ 摘掉 Windows 分支的
    //   守卫仍然绿（探针当场抓到的松判据，2026-12-08）。
    const addLines = src
      .split('\n')
      .filter((l) => /pids\.add\(/.test(l))
    expect(
      addLines.length,
      '清场壳里找不到「把 pid 加进集合」的那一行 ⇒ 端口判据被改了形态（或被摘了）',
    ).toBeGreaterThan(0)
    for (const line of addLines) {
      expect(
        line,
        `把 pid 加进集合的那一行没有挡住 pid 0 ⇒ 可能去 taskkill /PID 0：` +
          `${line.trim()}`,
      ).toMatch(/!==\s*['"]0['"]/)
    }
  })

  it('R4 后端端口的老纪律不许被删（两个端口口径一致）', () => {
    const src = readFileSync(GLOBAL_SETUP, 'utf-8')
    // ⚠️ 必须钉**调用点**（带端口参数的那次调用）而不是「文件里有没有这个名字」——
    //   函数**定义**里也有这个名字 ⇒ 查名字永远绿 ⇒ 守卫成了装饰
    //   （2026-12-08 实测：探针删掉调用点后，这条判据仍然绿 ⇒ 当场收紧）。
    expect(
      src,
      'globalSetup 里没有 await assertBackendPortFree(BACKEND_PORT) ⇒ 后端端口又没人守了',
    ).toMatch(/await\s+assertBackendPortFree\s*\(\s*BACKEND_PORT\s*\)/)
  })

  it('R5 ⭐ 反向自检: 判据本体必须还认得出一份坏配置（否则 R1/R2 恒绿 = 装饰）', () => {
    const bad: WebServerLike = {
      reuseExistingServer: true,
      command: 'node node_modules/vite/bin/vite.js --port 13100 --strictPort',
    }
    const violations = isolationViolations(bad)
    expect(
      violations.length,
      '判据本体对「reuseExistingServer: true + 直接调 vite」这种坏配置毫无反应 ⇒ ' +
        'R1/R2 是装饰（守卫永远绿，什么都拦不住）',
    ).toBeGreaterThan(0)
    expect(violations.join(' | ')).toContain('reuseExistingServer')
    expect(violations.join(' | ')).toContain('e2e-frontend-server.mjs')
  })
})
