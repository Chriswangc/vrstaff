/**
 * ============================================================
 * permissionVisibility.spec.ts — 界面显示的权限 == 后端实际生效的
 * ============================================================
 *
 * 缺陷背景 (2026-10-30 批次 8-O):
 *
 *   ① ⭐⭐⭐ 前端按「角色名」判断能力, 后端按「权限码」判断 ⇒ 两套口径。
 *      自定义角色的 roles 里是 role_<hex12> ⇒ 按角色名判时**一个能力都判不出来**,
 *      而后端是放行的 ⇒ 管理员配了权限、界面却一点反应都没有。
 *   ② ⭐⭐ 角色快照永不刷新 ⇒ 提权/降权要重新登录才看得到。
 *   ③ ⭐⭐ 角色徽标显示裸 role_<hex12>。
 *   ④ ⭐⭐ 通知抽屉把「没权限看」演成「没有待办」。
 *
 * ⭐ 为什么这些必须在**浏览器级**再钉一遍 (vitest / pytest 已经各有一层):
 *   vitest 把 api/tasks 整个 mock 掉了, 那里验不到"后端真的下发了权限码";
 *   pytest 验不到"界面真的按那个权限码显示了入口"。
 *   这条链上隔着 HTTP、SQLite、RBAC 解析 —— 只有真实浏览器能连起来验。
 *
 * ⭐ 断言纪律:
 *   · **跨源核对** —— 界面上的可见性必须与后端 `/api/auth/me` 下发的
 *     权限码一致(不写死"应该是 admin"这类具体字符串)。
 *   · 断言"**不该出现的没出现**"(裸 id / 空态文案), 而不是"某句话出现了"。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { createRole, createUser, freshContext, loginAs, makeEditor } from './roles'
import { adminToken } from './api'
import { createPendingApproval, rejectPendingByTitle } from './approvalFixtures'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 600_000 })

/** 每次运行唯一 —— 用例之间绝不靠"上一条留下的数据"。 */
function probeName(kind: string): string {
  return `8O 探针${kind} ${Date.now()}-${Math.floor(Math.random() * 10000)}`
}

/** 让 admin 的页面挂上应用外壳(造角色/用户要用页内 fetch, 需要同源上下文)。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/**
 * ⭐⭐⭐ 造一个**自定义角色** + 一个持有它的用户。
 *
 * 为什么必须是自定义角色: 系统角色(admin/editor/viewer)在旧实现里
 * 按角色名也能判出来 ⇒ 缺陷看不见。只有自定义角色(roles 里是 role_<hex12>)
 * 才会让"按角色名判"彻底失效。
 */
async function makeCustomRoleUser(page: Page) {
  const roleName = probeName('角色')
  const roleId = await createRole(page, roleName, [
    'perm_task_read',
    'perm_task_create',
    'perm_action_execute',
  ])
  const username = probeName('用户')
  const password = await createUser(page, username, roleId)
  return { roleName, roleId, username, password }
}

/**
 * ⭐⭐ `makeEditor` 住在 **roles.ts**(与 createUser / freshContext 同居)——
 *   理由见那里: 这段逻辑只该有一份, 各 spec 各抄一份就是第二真相源。
 *   ⚠️⚠️ 2026-12-08 转正时发现本文件原来还**自己抄了一份**, 而且**参数顺序是反的**
 *   (`makeEditor(page, request)` vs roles.ts 的 `makeEditor(request, page)`)
 *   ⇒ 两份都在, 迟早有一处调用点写错顺序 ⇒ 静默把 request 当成 page 用
 *   (类型上都是对象 ⇒ TS 不报错 ⇒ 运行时才炸, 症状极像"夹具造不出来")。
 *   ⇒ 现在统一用 roles.ts 那一份, 本地的副本已删。
 */

test.describe('界面显示的权限 == 后端实际生效的（浏览器级）', () => {
  test('⭐⭐⭐ 自定义角色被授予 task:create 后, 界面上真的看得见「新建任务」', async ({
    page,
    browser,
  }) => {
    await openApp(page)
    const probe = await makeCustomRoleUser(page)

    // ── 独立来源: 后端真的放行了、也真的下发了权限码 ─────────────
    const baseURL = test.info().project.use.baseURL
    const { ctx: userCtx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, probe.username, probe.password)

      const me = await userPage.evaluate(async () => {
        const token = localStorage.getItem('vrstaff_access_token')
        const res = await fetch('/api/auth/me', { headers: { Authorization: `Bearer ${token}` } })
        return res.json()
      })
      expect(
        me.permissions ?? [],
        '后端 /api/auth/me 没下发 task:create —— 前端根本无从判断',
      ).toContain('task:create')

      // ── 界面层: 入口必须看得见 ────────────────────────────────
      await gotoView(userPage, 'tasks')
      await expect(userPage.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
      await expect(
        userPage.getByRole('button', { name: /新建任务/ }),
        '自定义角色被授予了 task:create, 界面上却没有「新建任务」入口 ⇒ 界面与后端脱节',
      ).toBeVisible({ timeout: 30_000 })
    } finally {
      await userCtx.close().catch(() => undefined)
    }
  })

  test('⭐⭐⭐ 角色徽标显示**角色名**, 不是裸 role id', async ({ page, browser }) => {
    await openApp(page)
    const probe = await makeCustomRoleUser(page)

    const baseURL = test.info().project.use.baseURL
    const { ctx: userCtx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, probe.username, probe.password)

      // 用户菜单在顶栏 ⇒ 点开才有内容(antd Dropdown 懒渲染)
      await userPage.getByRole('button', { name: /账号/ }).click()
      const menu = userPage.locator('.ant-dropdown')
      await expect(
        menu,
        '用户菜单没展开 —— 可能入口的锚点变了(断言写错, 不是产品缺陷)',
      ).toBeVisible({ timeout: 20_000 })

      await expect(
        menu,
        '角色徽标没有显示角色名 ⇒ 自定义角色在界面上是隐形的',
      ).toContainText(probe.roleName)

      // ⭐⭐ 8-W: 改成会重试的断言
      await expect(
        menu,
        '裸 role id 出现在用户菜单里 —— 界面在把内部标识当人话显示',
      ).not.toContainText(probe.roleId, { timeout: 20_000 })
    } finally {
      await userCtx.close().catch(() => undefined)
    }
  })

  test('⭐⭐⭐ 通知抽屉: 没审批权限时**不得**说「暂无待审批动作」', async ({ page, browser }) => {
    await openApp(page)
    const probe = await makeCustomRoleUser(page)

    const baseURL = test.info().project.use.baseURL
    const { ctx: userCtx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, probe.username, probe.password)

      // 点开通知 FAB
      await userPage.getByTestId('message-dock-fab').click()
      const drawer = userPage.getByTestId('notification-drawer')
      await expect(drawer, '通知抽屉没打开').toBeVisible({ timeout: 20_000 })

      // ⭐ 核心断言: 「没有待办」那句**不能**出现 ——
      //   自定义角色没有 action:approve ⇒ 后端 403 ⇒ 「没权限看」≠「没有待办」。
      await expect(
        drawer.getByTestId('notification-approvals-forbidden'),
        '没有 action:approve 的用户, 通知抽屉没有提示「你没有审批权限」',
      ).toBeVisible({ timeout: 20_000 })
      await expect(
        drawer,
        '「暂无待审批动作」出现了 ⇒ 把「没权限看」演成了「没有待办」, 审批会被静默跳过',
      ).not.toContainText('暂无待审批动作')
    } finally {
      await userCtx.close().catch(() => undefined)
    }
  })

  test('⭐⭐ 通知抽屉里的审批条目是标题与人名, 不是裸 id', async ({ page, request }) => {
    // ⚠️⚠️ 2026-12-08 切片 4 · 4-15: 本条**已转正**（原先整条 test.skip(true)）。
    //   跳过理由（「夹具造不出来」+「本机未跑完整栈」）在 4-11/4-14 之后**双双失效**
    //   ⇒ 转正前, 这条「通知条目显示人话」的浏览器级回归是**零覆盖**。
    await openApp(page)

    // ⚠️ 发起人必须是 editor: admin 建的待办自己批不掉 ⇒ 会永远挂着污染别的用例。
    const editor = await makeEditor(request, page)
    const title = probeName('通知条目')
    const fx = await createPendingApproval(request, { token: editor.token, title })

    try {
      // admin 有 action:approve ⇒ 能看到待办
      await page.getByTestId('message-dock-fab').click()
      const drawer = page.getByTestId('notification-drawer')
      await expect(drawer, '通知抽屉没打开').toBeVisible({ timeout: 20_000 })

      // ⭐⭐ 判据落在**审批单号**上(不是"那一行"): 多步 harness ⇒ 同一标题下
      //   可能有多条待批单 ⇒ 按标题找会匹配多行 ⇒ strict mode 直接报错。
      const item = drawer.getByTestId(`notification-approval-${fx.approvalId}`)
      await expect(item, '通知抽屉里没有这条待办').toBeVisible({ timeout: 30_000 })

      // ⭐⭐ 8-W: 改成会重试的断言(条目内容是异步渲染的)
      await expect(item, '通知条目里没有任务标题').toContainText(title, { timeout: 20_000 })
      // ⭐⭐⭐ 发起人必须是**人名**(不是裸 user_id) —— 通知抽屉这一处
      //   与审批中心是**两个不同的渲染点**, 各自都可能漏改。
      await expect(
        item,
        '通知条目里没有发起人的可读名 —— 发起人列仍在显示内部标识',
      ).toContainText(editor.name, { timeout: 20_000 })
      await expect(
        item,
        '裸 task_id 出现在通知条目里 —— 任务列仍在显示内部标识',
      ).not.toContainText(fx.taskId, { timeout: 20_000 })
      // ⚠️⚠️ 界面有可能是"截断显示"(NotificationDrawer.tsx 的回落是
      //   `task_id.slice(0, 12)`) ⇒ 只查全串会漏掉 ⇒ 必须同时查前缀。
      await expect(
        item,
        'task_id 的**前缀**出现在通知条目里 —— 任务列在截断显示内部标识',
      ).not.toContainText(fx.taskId.slice(0, 12), { timeout: 20_000 })
    } finally {
      // ⭐⭐ 按**标题**扫掉所有残留待批单(多步 harness ⇒ 可能不止一条)
      await rejectPendingByTitle(request, title)
    }
  })

  test('⭐⭐ 改角色后刷新页面就拿得到新权限(不必重新登录)', async ({ page, request, browser }) => {
    await openApp(page)
    const probe = await makeCustomRoleUser(page)

    // 先给这个角色去掉 task:create ⇒ 该用户看不到「新建任务」
    const status = await request.put(`/api/admin/roles/${probe.roleId}`, {
      headers: { Authorization: `Bearer ${adminToken()}` },
      data: { permission_ids: ['perm_task_read'] },
    })
    expect(status.status(), '改自定义角色的权限矩阵失败').toBe(200)

    const baseURL = test.info().project.use.baseURL
    const { ctx: userCtx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, probe.username, probe.password)

      await gotoView(userPage, 'tasks')
      await expect(userPage.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
      await expect(
        userPage.getByRole('button', { name: /新建任务/ }),
        '权限矩阵里没有 task:create, 界面上却有「新建任务」入口',
      ).toHaveCount(0)

      // ── 管理员把 task:create 加回去 ───────────────────────────
      const status2 = await request.put(`/api/admin/roles/${probe.roleId}`, {
        headers: { Authorization: `Bearer ${adminToken()}` },
        data: { permission_ids: ['perm_task_read', 'perm_task_create'] },
      })
      expect(status2.status(), '加回 task:create 失败').toBe(200)

      // ⭐ **刷新页面**(不重新登录) ⇒ 应当拿得到新权限
      await userPage.reload()
      await gotoView(userPage, 'tasks')
      await expect(userPage.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
      await expect(
        userPage.getByRole('button', { name: /新建任务/ }),
        '矩阵改完刷新页面, 界面上仍没有「新建任务」⇒ 前端快照没跟着更新',
      ).toBeVisible({ timeout: 30_000 })
    } finally {
      await userCtx.close().catch(() => undefined)
    }
  })
})
