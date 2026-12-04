/**
 * ============================================================
 * roles.ts — 浏览器级用例的**多角色** helper
 * ============================================================
 *
 * 为什么要有这个文件 (2026-10-29 批次 8-F):
 *   审批与执行是分离的 —— `action:approve` 只有 admin 有(app/rbac.py:37),
 *   而"发起人不能自己批"(app/tasks/approval.py::self_approval_denied)。
 *   ⇒ 要在**浏览器层**验这条安全属性, 就必须有**两个角色**在跑。
 *
 * ⭐ 为什么这些逻辑**只住这一份**:
 *   taskflow.spec.ts 里已经有一份"用 admin 造 editor + editor 登录"的实现。
 *   再抄一份到 approvals.spec.ts 就是**第二真相源** —— 本项目最忌讳的那类病:
 *   改了一边, 另一边静默失配, 症状是"权限分离整个是假的", 与产品缺陷
 *   极难区分(实测过: 角色分离整个没发生, 但界面看起来一切正常)。
 *
 * ⚠️ 为什么"造 editor"要走**页内 fetch**而不是 page.request:
 *   应用 token 在 localStorage, 由 api/client.ts 手工拼 Authorization 头;
 *   page.request 不带这个头 ⇒ 401 —— 而 401 在这里极易被误读成
 *   "这个功能不存在"。
 */

import { expect, type APIRequestContext, type Browser, type BrowserContext, type Page } from '@playwright/test'
import { apiLogin } from './api'

/**
 * 登录。antd 双汉字按钮的可访问名带空格 → 用容忍空白的正则。
 *
 * ⚠️ 必须先确认"确实在登录页": 否则下面的 fill 会**无限等** ——
 *   Playwright 的 action 默认没有超时(只有 navigation 与 expect 有),
 *   于是"登录表单没出现"会表现成整条用例空转到超时,
 *   而不是一句"没找到登录表单"。
 */
export async function loginAs(page: Page, username: string, password: string): Promise<void> {
  await page.goto('/')
  const userInput = page.getByPlaceholder('用户名')
  await expect(
    userInput,
    '这个浏览器里没有登录表单 —— 登录态很可能被继承了(storageState)',
  ).toBeVisible({ timeout: 10_000 })
  await userInput.fill(username, { timeout: 20_000 })
  await page.getByPlaceholder('密码').fill(password, { timeout: 20_000 })
  await page.getByRole('button', { name: /登\s*录/ }).click({ timeout: 20_000 })
  try {
    // ⭐ 2026-10-29 双模块 IA: 首屏是**知识库对话**(默认模块), 名册在另一个模块的
    //   画布上 ⇒ 这里守"应用外壳挂上了"(登录成功), 不再守"名册卡片出现了"。
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  } catch (e) {
    // ⚠️ 报错要带**页面上真正看到的东西**: 只说"元素没出现"的话,
    //   排查方向会跑偏到"应用没挂上", 而真实原因可能是"还在登录页"。
    const body = (await page.locator('body').innerText().catch(() => '')).slice(0, 300) // e2e-allow: 报错信息里附页面文本(不是断言)
    throw new Error(`登录后没进应用。页面可见文本: ${body}\n原始错误: ${e}`)
  }
}

/**
 * 用 admin 身份建一个用户, 返回它的初始密码。
 *
 * @param roleId 角色 id —— 通常是 `role_editor` / `role_admin` / `role_viewer`,
 *   也可以是**自定义角色的 id** (8-M 起: 自定义角色的权限真的生效了,
 *   所以浏览器级用例得以用"自定义角色 + 一个用户"验权限链)。
 *   (系统角色 id ↔ RBAC 短名的映射: 后端 app/rbac.py::SYSTEM_ROLE_ID_TO_NAME。)
 *
 * ⚠️ 走**页内 fetch** 而不是 page.request: 见文件头说明。
 */
export async function createUser(page: Page, username: string, roleId: string): Promise<string> {
  const out = await page.evaluate(async (arg) => {
    const token = localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/admin/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        username: arg.name,
        role_ids: [arg.roleId],
        must_change_password: false,
      }),
    })
    return { status: res.status, body: await res.text() }
  }, { name: username, roleId })

  expect(out.status, `建 ${roleId} 用户失败: ${out.body}`).toBe(201)
  return JSON.parse(out.body).initial_password as string
}

/**
 * 造一个 **editor** 用户并拿到它的 token。
 *
 * ⭐⭐ 为什么夹具的发起人必须是 editor 而不是 admin:
 *   审批单的 requested_by = **任务发起人**(app/tasks/runner.py:235),
 *   而自审批会被拦(批准与拒绝**都**拦) ⇒ 用 admin 建的任务,
 *   admin 自己永远批不掉它 ⇒ 那条待办会**永远挂着**, 把后面
 *   "审批中心为空"的用例全部污染。
 *   ⇒ 夹具一律 editor 发起、admin 审批 —— 这正是"执行与审批分离"。
 *
 * ⚠️ 为什么住在这个文件(而不是各 spec 自己抄一份):
 *   2026-11-01 批次 8-X 实测事故: taskActionScope.spec.ts 用 **admin** 建任务,
 *   留下一条永远批不掉的待批单 ⇒ 后面 taskflow.spec.ts 的「审批中心是空的」
 *   断言**永远不成立** ⇒ 红在另一个用例上, 与病因隔了三层。
 *   ⇒ 这段逻辑只该有一份: approvals.spec.ts 与 taskActionScope.spec.ts 共用。
 *
 * @param request request fixture(用它换 token: 走前端同源的 /api/auth/login)
 * @param page    用来造用户的页面(admin 登录态; 建用户必须走**页内 fetch**)
 */
export async function makeEditor(
  request: APIRequestContext,
  page: Page,
): Promise<{ name: string; token: string }> {
  const name = `e2e_editor_${Date.now()}_${Math.floor(Math.random() * 10000)}`
  const password = await createUser(page, name, 'role_editor')
  const token = await apiLogin(request, name, password)
  return { name, token }
}

/**
 * 用 admin 身份建一个角色, 返回 role_id。
 *
 * @param permissionIds permissions 表里的**权限 id** (如 `perm_task_read`),
 *   不是权限码 —— 关联表存的是 id。
 *
 * ⚠️ 这份实现**只住这一份**: admin.spec.ts 与 rolePermissions.spec.ts 都用它,
 *   免得两处各写一遍后静默失配。
 */
export async function createRole(
  page: Page,
  name: string,
  permissionIds: string[],
): Promise<string> {
  await page.goto('/')
  const out = await page.evaluate(
    async ({ n, pids }) => {
      const token = localStorage.getItem('vrstaff_access_token')
      const res = await fetch('/api/admin/roles', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ name: n, description: 'e2e', permission_ids: pids }),
      })
      return { status: res.status, body: await res.text() }
    },
    { n: name, pids: permissionIds },
  )
  expect(out.status, `建角色失败: ${out.body}`).toBe(201)
  return JSON.parse(out.body).role_id as string
}

/**
 * 改某个角色的权限矩阵 (自定义角色)。返回 HTTP 状态码。
 *
 * ⚠️ 8-M: 系统角色改矩阵会被后端拒 (409) —— 这个 helper 只用于自定义角色。
 */
export async function updateRolePermissions(
  page: Page,
  roleId: string,
  permissionIds: string[],
): Promise<number> {
  await page.goto('/')
  const status = await page.evaluate(
    async ({ rid, pids }) => {
      const token = localStorage.getItem('vrstaff_access_token')
      const res = await fetch(`/api/admin/roles/${rid}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ permission_ids: pids }),
      })
      return res.status
    },
    { rid: roleId, pids: permissionIds },
  )
  return status
}

/** 读回某个角色的权限 code 列表 (按角色名)。 */
export async function fetchRolePermissions(page: Page, name: string): Promise<string[]> {
  await page.goto('/')
  return page.evaluate(async (n) => {
    const token = localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/admin/roles', {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) throw new Error(`查角色列表失败: ${res.status}`)
    const body = await res.json()
    const r = (body.roles || []).find((x: { name: string }) => x.name === n)
    if (!r) throw new Error(`角色 ${n} 不在列表里`)
    return r.permissions as string[]
  }, name)
}

/**
 * 用**当前登录态**打一个后端端点, 只取 HTTP 状态码。
 *
 * ⭐ 为什么单独有个 helper: 8-M 要验的是"改完矩阵, **同一个登录态**的下一个
 *   请求就是新权限" —— 这条性质要求**不重新登录**、不刷新页面,
 *   所以必须能在页内现打一个请求看状态码。
 */
export async function fetchStatus(page: Page, path: string): Promise<number> {
  return page.evaluate(async (p) => {
    const token = localStorage.getItem('vrstaff_access_token')
    const res = await fetch(p, { headers: { Authorization: `Bearer ${token}` } })
    return res.status
  }, path)
}

/**
 * 开一个**干净**的浏览器上下文(不带任何人的登录态)。
 *
 * ⚠️⚠️⚠️ 手工 newContext() **会继承**配置里的 context 选项
 *   (use.storageState / use.baseURL) —— 实测确认, 不是"不继承"。
 *   于是这个"editor 浏览器"其实**带着 admin 的登录态**, 界面上根本没有登录表单。
 *   症状极具欺骗性: 用例卡在"waiting for getByPlaceholder('用户名')",
 *   而报错完全看不出"这个浏览器已经是别人了"; 界面上明明是登录后的主界面。
 *   (实测: 这条用例因此空转了整整 10 分钟, 直到用例超时才暴露。)
 *   反过来也解释了"为什么任务一条都没建出来" —— 建任务的其实是 admin,
 *   **角色分离整个是假的**。
 *   ⇒ 修法: 显式把 baseURL 写出来(别指望它继承), 并且**清空** storageState。
 */
export async function freshContext(
  browser: Browser,
  // ⚠️ 8-J 类型检查: `test.info().project.use.baseURL` 的类型是 `string | undefined`
  //   (playwright 的 use 选项都可省) ⇒ 这里必须收宽成可空,
  //   运行时仍由下面那行 `expect(baseURL).toBeTruthy()` 把关(带明确文案)。
  baseURL: string | undefined,
): Promise<{ ctx: BrowserContext; page: Page }> {
  expect(baseURL, 'playwright 配置里没有 baseURL —— 用例没法自己开页面').toBeTruthy()
  const ctx = await browser.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  })
  return { ctx, page: await ctx.newPage() }
}
