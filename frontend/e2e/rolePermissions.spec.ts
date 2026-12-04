/**
 * ============================================================
 * rolePermissions.spec.ts — 角色权限矩阵「真的生效」（浏览器级）
 * ============================================================
 *
 * ⭐⭐ 这条 spec 守的是 8-M 的核心性质, 而且**只在浏览器层守得住**:
 *
 *   8-M 之前:
 *     · 自定义角色的 role_id 被原样传进硬编码字典查表 ⇒ 权限集恒为空
 *       ⇒ 该用户所有受保护端点 403、连 public 文档都检索不到;
 *     · 管理界面里的权限矩阵"存了、显示变了、鉴权不认" ⇒ 写了不生效。
 *
 *   ⇒ 后端单测能证明"解析函数返回了正确的集合", 但**证明不了**
 *     "这个用户在浏览器里真的用上了那个能力"。
 *     本 spec 用**真实登录 + 真实请求**把这件事走通。
 *
 * ⭐ 断言纪律:
 *   · 判据是**效果**: 这个用户的请求到底返回 200 还是 403,
 *     而不是"某个函数被调用过" —— 后者在"机制在、效果错"时全绿。
 *   · 跨身份用**两个浏览器上下文**(admin + 被授权的用户),
 *     绝不共用一个 page ⇒ 否则改权限的是 admin, 测的却是 admin 自己。
 *   · 业务文案不写死: 角色名/用户名用时间戳生成, 界面锚点用 testid。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import {
  createRole,
  createUser,
  fetchStatus,
  freshContext,
  loginAs,
  updateRolePermissions,
} from './roles'

test.use({ storageState: AUTH_STATE_PATH })

/** 只认路径, 别把 query string 也算进去。 */
function isTasksApi(url: string): boolean {
  try {
    return new URL(url).pathname === '/api/tasks'
  } catch {
    return false
  }
}

test.describe('角色权限矩阵真的生效（浏览器级）', () => {
  test('⭐⭐ 自定义角色配了 task:read → 该用户真的能打开任务台', async ({ page, browser }) => {
    test.setTimeout(240_000)
    const stamp = Date.now()
    const roleName = `e2e_perm_ok_${stamp}`
    const username = `e2e_perm_ok_user_${stamp}`

    // ── admin 建自定义角色 (只给 task:read) + 建用户并分配该角色 ──
    await page.goto('/')
    const roleId = await createRole(page, roleName, ['perm_task_read'])
    const password = await createUser(page, username, roleId)

    // ── 另一个身份登录 (干净上下文, 不带 admin 的登录态) ──
    const baseURL = test.info().project.use.baseURL
    const { ctx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, username, password)

      // ⭐ 效果层: 任务台的数据请求真的 200
      const respPromise = userPage.waitForResponse(
        (r) => isTasksApi(r.url()) && r.status() === 200,
        { timeout: 60_000 },
      )
      await gotoView(userPage, 'tasks')
      const resp = await respPromise
      expect(resp.status(), '配了 task:read 的自定义角色, 任务台请求却不是 200').toBe(200)

      await expect(userPage.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 30_000 })
    } finally {
      await ctx.close()
    }
  })

  test('⭐⭐ admin 改掉矩阵 → 同一个登录态的下一个请求立刻被拒 (无需重登)', async ({ page, browser }) => {
    test.setTimeout(240_000)
    const stamp = Date.now()
    const roleName = `e2e_perm_revoke_${stamp}`
    const username = `e2e_perm_revoke_user_${stamp}`

    await page.goto('/')
    const roleId = await createRole(page, roleName, ['perm_task_read'])
    const password = await createUser(page, username, roleId)

    const baseURL = test.info().project.use.baseURL
    const { ctx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, username, password)

      // 初始: 有权限 ⇒ 200
      expect(await fetchStatus(userPage, '/api/tasks'), '初始就该是 200').toBe(200)

      // ── admin 把矩阵勾空 ──
      const st = await updateRolePermissions(page, roleId, [])
      expect(st, 'admin 改矩阵没成功').toBe(200)

      // ⭐ 同一个登录态, **不重登不刷新** ⇒ 下一个请求就该 403
      const after = await fetchStatus(userPage, '/api/tasks')
      expect(
        after,
        '矩阵改了却仍然放行 —— 权限矩阵"写了不生效"的原始形态',
      ).toBe(403)
    } finally {
      await ctx.close()
    }
  })

  test('⭐⭐ 系统角色的权限矩阵在界面上不可勾选 (界面不许许诺做不到的事)', async ({ page }) => {
    test.setTimeout(120_000)
    await page.goto('/')
    await gotoView(page, 'admin')
    await page.getByRole('tab', { name: '角色权限' }).click()
    await expect(page.getByRole('tab', { name: '角色权限' })).toBeVisible({ timeout: 20_000 })

    await page.getByRole('button', { name: '编辑角色 admin' }).click({ timeout: 20_000 })
    const modal = page.getByRole('dialog')
    await expect(modal).toBeVisible({ timeout: 20_000 })

    const matrix = modal.locator('[data-testid="role-perm-matrix"]')
    await expect(matrix, '权限矩阵没渲染出来').toBeVisible({ timeout: 20_000 })
    await expect(matrix).toHaveAttribute('data-readonly', 'true')

    // ⚠️ 逐个断言: 只要有一个可勾, 用户就会以为"这里能改"
    const boxes = matrix.locator('input[type="checkbox"]')
    const n = await boxes.count()
    expect(n, '矩阵里一个勾选框都没有 —— 断言落空了').toBeGreaterThan(0)
    for (let i = 0; i < n; i++) {
      await expect(boxes.nth(i), '系统角色的权限勾选框仍可点 —— 界面在骗人').toBeDisabled()
    }

    // 只读说明必须看得见 (只禁用手却不解释 = 用户以为页面坏了)
    await expect(modal.getByTestId('role-perm-readonly-note')).toBeVisible({ timeout: 15_000 })
  })
})
