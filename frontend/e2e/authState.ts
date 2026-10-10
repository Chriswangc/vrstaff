/**
 * ============================================================
 * authState — 复用一次登录态 (Playwright storageState)
 * ============================================================
 *
 * 为什么不在每条用例里登录:
 *   浏览器级测试每条 3-10 秒, 登录 + 等首屏渲染就要 1-2 秒。复用
 *   storageState 让每条用例只测它真正关心的那一段。
 *   ⚠️ 但**登录本身必须是一条用例** —— 否则"登录页能登录"这件事
 *   就没人守了(见 identity.spec.ts 的第一条)。
 *
 * 凭据从 globalSetup 写进 process.env(E2E_ADMIN_PASSWORD), 不硬编码在
 * 任何 spec 里 —— 硬编码凭据是安全扫描红线。
 *
 * ⚠️ localStorage 的 key 与形状取自**真实实现**, 不是猜的:
 *   - `vrstaff_access_token` / `vrstaff_refresh_token`  (api/client.ts:12-13)
 *   - `vrstaff_user` = JSON.stringify(UserInfo)         (stores/auth.ts:35,49)
 *   App 启动时 `initFromStorage()` 先读 token 再读 user, 少一个就
 *   当成未登录 —— 写错 key 的表现是"用例莫名跳回登录页", 极难定位。
 */

import { chromium } from '@playwright/test'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))
export const AUTH_STATE_PATH = resolve(__dirname, '.auth-state.json')

/** 与 api/client.ts + stores/auth.ts 保持一致。改那边必须改这里。 */
export const STORAGE_KEYS = {
  access: 'vrstaff_access_token',
  refresh: 'vrstaff_refresh_token',
  user: 'vrstaff_user',
} as const

interface LoginResponse {
  access_token: string
  refresh_token: string
  user: { id: string; username: string; roles: string[] }
}

/**
 * 登录一次并把 storageState 落盘。
 *
 * ⭐ 走**真实 API** 而不是填表单: 这里只是拿一份 token, 表单交互
 *   由登录用例自己验(各司其职 —— 别让 helper 偷偷把被测路径替换掉,
 *   那样 helper 就成了"什么都验不到但看起来在跑"的那种代码)。
 *
 * ⚠️ 用 `addInitScript` 而不是 `page.goto(origin)` + `localStorage.setItem`:
 *   前者不依赖 origin 且在每次导航前生效, 因此可以在 **globalSetup 阶段**
 *   调用(那时 vite 还没起, 等它就绪会与 webServer 死锁); 后者必须先有
 *   一个已加载的同源页面, 在 globalSetup 里拿不到。
 */
export async function setupAuthState(backendUrl: string, password: string): Promise<void> {
  const resp = await fetch(`${backendUrl}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: 'admin', password }),
  })
  if (!resp.ok) {
    throw new Error(`E2E 后端登录失败: ${resp.status} ${await resp.text()}`)
  }
  const body = (await resp.json()) as LoginResponse

  const browser = await chromium.launch()
  try {
    const context = await browser.newContext()
    const page = await context.newPage()
    await page.addInitScript(
      (data: { accessKey: string; access: string; refreshKey: string; refresh: string; userKey: string; user: string }) => {
        window.localStorage.setItem(data.accessKey, data.access)
        window.localStorage.setItem(data.refreshKey, data.refresh)
        window.localStorage.setItem(data.userKey, data.user)
      },
      {
        accessKey: STORAGE_KEYS.access,
        access: body.access_token,
        refreshKey: STORAGE_KEYS.refresh,
        refresh: body.refresh_token,
        userKey: STORAGE_KEYS.user,
        user: JSON.stringify(body.user),
      },
    )
    // ⚠️ 不能 goto(此刻 vite 尚未启动, 一定会失败); 但 storageState 需要
    //   至少一次导航来捕获 origin 的 localStorage。这里用**快退**导航:
    //   `waitUntil: 'commit'` 只等响应头到达, vite 未起时依然会抛,
    //   所以外面兜一层 —— 无论成败都继续导出 storageState, 因为
    //   initScript 已经在 addInitScript 阶段挂上了, 用例里每次导航都会重放。
    await page
      .goto(process.env.E2E_FRONTEND_ORIGIN || 'http://localhost:13100/', {
        waitUntil: 'commit',
        timeout: 5_000,
      })
      .catch(() => {
        /* vite 未起是预期情况; storageState 仍会带上已注册的 origin */
      })
    await context.storageState({ path: AUTH_STATE_PATH })
  } finally {
    await browser.close()
  }
}