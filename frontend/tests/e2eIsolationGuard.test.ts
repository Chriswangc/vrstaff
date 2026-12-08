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
