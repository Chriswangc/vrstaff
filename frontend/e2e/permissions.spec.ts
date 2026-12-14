/**
 * ============================================================
 * permissions.spec.ts — 权限门（浏览器级 · 真实非 admin 账号）
 * ============================================================
 *
 * 为什么要有这一份:
 *   改动之前, **所有**浏览器级用例都用 admin 登录态 —— 于是
 *   `canSee('admin', roles)` 这道门只在单测里被验过:
 *     frontend/tests/viewsRegistry.test.ts 只断言纯函数返回 false。
 *   纯函数返回 false ≠ 界面上真的看不见 ——
 *   ModuleRail 里那行 `canSee('admin', user?.roles) && (...)` 一旦被改坏
 *   (比如 user.roles 取错字段、user 还没加载就渲染),
 *   浏览器层**任何人都不看**: 左栏会冒出「管理」入口,
 *   而点了之后后端会 403 —— 用户看到的是一个点不动的按钮。
 *
 * ⭐ 为什么必须是**真实 viewer 账号**, 而不是伪造的 localStorage:
 *   伪造 localStorage 只能测"前端按 claims 画了什么",
 *   测不到"后端真的不给 viewer 这个权限"。
 *   这里两头都验: 界面看不见 + API 403。
 *
 * ⚠️ 账号是会话期生成的: 跑完就残留在隔离后端的库里(临时目录, 随进程清掉)。
 *   绝不用固定用户名 —— 固定名会在重跑时撞上"用户已存在"。
 */

import { test, expect, type Page, type Browser } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView, openSettings } from './nav'
import { adminToken, apiGetStatus } from './api'

test.describe.configure({ timeout: 120_000 })

/** 造一个 viewer 用户, 返回 {username, password}。 */
async function createViewer(page: Page, username: string): Promise<string> {
  const out = await page.evaluate(async (name) => {
    const token = localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/admin/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        username: name,
        role_ids: ['role_viewer'],
        must_change_password: false,
      }),
    })
    return { status: res.status, body: await res.text() }
  }, username)

  expect(out.status, `建 viewer 用户失败: ${out.body}`).toBe(201)
  return JSON.parse(out.body).initial_password as string
}

/** 用真实表单登录 (不伪造 localStorage —— 那样测不到后端那一半)。 */
async function loginAs(page: Page, username: string, password: string): Promise<void> {
  await page.goto('/')
  const userInput = page.getByPlaceholder('用户名')
  await expect(
    userInput,
    '这个浏览器里没有登录表单 —— 登录态很可能被继承了(storageState)',
  ).toBeVisible({ timeout: 15_000 })
  await userInput.fill(username, { timeout: 20_000 })
  await page.getByPlaceholder('密码').fill(password, { timeout: 20_000 })
  await page.getByRole('button', { name: /登\s*录/ }).click({ timeout: 20_000 })
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

test.describe('权限门 · 非 admin 账号（浏览器级）', () => {
  test('⭐ viewer 登录 → 左栏没有「管理」入口', async ({ page, browser }: { page: Page; browser: Browser }) => {
    // 用 admin 造账号
    const adminCtx = await browser.newContext({ storageState: AUTH_STATE_PATH })
    const adminPage = await adminCtx.newPage()
    await adminPage.goto('/')
    await expect(adminPage.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    const username = `e2e_viewer_${Date.now()}`
    const password = await createViewer(adminPage, username)
    await adminCtx.close()

    // 用 viewer 登录 (独立 context, 不带 admin 的登录态)
    const viewerCtx = await browser.newContext()
    const viewerPage = await viewerCtx.newPage()
    try {
      await loginAs(viewerPage, username, password)

      // ⭐ 2026-12-15: 管理/拓展入口收在设置页里 ⇒ 先进设置页再核对
      await openSettings(viewerPage)

      // ⭐ 判据: **看不见**, 不是"不存在"(display:none 的元素仍在 DOM 里)
      await expect(
        viewerPage.getByTestId('settings-entry-admin'),
        'viewer 也能看到「管理」入口 —— 权限门没生效',
      ).toHaveCount(0, { timeout: 10_000 })

      // ⭐ 反向: 其它入口必须还在 —— 否则就成了"viewer 什么都看不见"
      await expect(viewerPage.getByTestId('settings-entry-extensions')).toBeVisible({ timeout: 10_000 })
      // 左栏的对话管理（会话分组）对 viewer 仍然可见
      await expect(viewerPage.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 10_000 })
    } finally {
      await viewerCtx.close()
    }
  })

  test('⭐ viewer 走 API 也拿不到管理权限(403, 不是前端藏起来而已)', async ({
    page,
    browser,
  }: { page: Page; browser: Browser }) => {
    const adminCtx = await browser.newContext({ storageState: AUTH_STATE_PATH })
    const adminPage = await adminCtx.newPage()
    await adminPage.goto('/')
    await expect(adminPage.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    const username = `e2e_viewer_api_${Date.now()}`
    const password = await createViewer(adminPage, username)
    await adminCtx.close()

    const viewerCtx = await browser.newContext()
    const viewerPage = await viewerCtx.newPage()
    try {
      await loginAs(viewerPage, username, password)

      // ⭐ 前端藏入口只是"礼貌"; 真正的门在后端。
      const out = await viewerPage.evaluate(async () => {
        const token = localStorage.getItem('vrstaff_access_token')
        const res = await fetch('/api/admin/users', {
          headers: { Authorization: `Bearer ${token}` },
        })
        return { status: res.status, body: (await res.text()).slice(0, 200) }
      })
      expect(out.status, `viewer 居然能读管理接口: ${out.body}`).toBe(403)
    } finally {
      await viewerCtx.close()
    }
  })

  test('⭐ viewer 打开知识图谱 → 看到的是种子图谱, 不是空白页', async ({
    page,
    browser,
  }: { page: Page; browser: Browser }) => {
    const adminCtx = await browser.newContext({ storageState: AUTH_STATE_PATH })
    const adminPage = await adminCtx.newPage()
    await adminPage.goto('/')
    await expect(adminPage.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    const username = `e2e_viewer_graph_${Date.now()}`
    const password = await createViewer(adminPage, username)
    await adminCtx.close()

    const viewerCtx = await browser.newContext()
    const viewerPage = await viewerCtx.newPage()
    try {
      await loginAs(viewerPage, username, password)
      await gotoView(viewerPage, 'graph')

      // 图谱统计条必须出现且有内容 —— 空白页与"0 个节点"是两回事
      const stats = viewerPage.getByTestId('graph-stats')
      await expect(stats, 'viewer 打开图谱抽屉没看到统计条').toBeVisible({ timeout: 30_000 })
      // ⭐⭐ 8-W: 改成会重试的断言(统计条内容是异步写进来的)
      await expect(stats, '图谱统计条是空的').not.toBeEmpty({ timeout: 20_000 })
    } finally {
      await viewerCtx.close()
    }
  })
})

test.describe('权限门 · admin 侧（浏览器级）', () => {
  /**
   * ⭐⭐ 只在**这一个** describe 里带登录态 (2026-10-29 修正)。
   *
   *   `playwright.config.ts` 的 `use` 里**没有** `storageState` ——
   *   于是默认 `page` 是**未登录**的, 页面渲染的是登录表单, 不是应用外壳。
   *   实测代价: "admin 仍然看得到「管理」入口"这条用例红在
   *   `expect(module-rail).toBeVisible()` 上, 失败信息只有一句
   *   "element(s) not found" —— 真因(没登录)完全看不出来。
   *
   *   ⚠️⚠️ **绝不能写在文件级** (实测踩过):
   *   文件级 `test.use({ storageState })` 会让 `browser.newContext()` 也**继承**它 ——
   *   于是上面三条 viewer 用例的"独立 context"其实带着 admin 登录态,
   *   登录表单根本不出现 ⇒ 三条一起红(而且症状是"没有登录表单",
   *   与"权限门坏了"毫无关系, 极具误导性)。
   *   ⇒ 登录态的作用域必须**精确到 describe**, 不是文件。
   */
  test.use({ storageState: AUTH_STATE_PATH })

  test('⭐ admin 仍然看得到「管理」入口(门不能把 admin 也关在外面)', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await openSettings(page)
    await expect(page.getByTestId('settings-entry-admin')).toBeVisible({ timeout: 15_000 })
  })
})
