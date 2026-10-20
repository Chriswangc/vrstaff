/**
 * ============================================================
 * admin.spec.ts — 管理：用户 / 团队 / 角色（浏览器级）
 * ============================================================
 *
 * 管理页是 RBAC 的操作面。用户能不能真正用到某个功能, 取决于这里
 * 建出来的用户带着哪些角色 —— 所以"创建用户"这条链路的每一步
 * (填名 → 选角色 → 拿到初始密码 → 出现在列表) 都值得在真浏览器里走一遍。
 *
 * ⚠️ 为什么"创建成功"不能只看列表里多了一行:
 *   后端创建用户时会生成一次性初始密码并只在弹窗里显示一次。
 *   漏掉这个弹窗 = 用户永远拿不到密码 = 账号建了却没人能登。
 *   那是"列表看起来完全正常"的故障, 只有走完整流程才看得见。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'

test.use({ storageState: AUTH_STATE_PATH })

/** 每次运行用同一个名字: 隔离库是一次性的, 重名反而能暴露"去重没做"的问题。 */
const NEW_USER = 'e2e_probe_user'

async function openAdmin(page: Page, tab = '用户管理'): Promise<void> {
  await page.goto('/')
  await page.getByTestId('nav-admin').click()
  await page.getByRole('tab', { name: tab }).click()
  await expect(page.getByRole('tab', { name: tab })).toBeVisible({ timeout: 20_000 })
}

test.describe('管理 · 用户（浏览器级）', () => {
  test('用户列表渲染出表头与 admin 本人', async ({ page }) => {
    await openAdmin(page)
    for (const col of ['用户名', '角色', '状态']) {
      await expect(page.getByRole('columnheader', { name: col })).toBeVisible({ timeout: 15_000 })
    }
    await expect(page.getByRole('cell', { name: 'admin' }).first()).toBeVisible({ timeout: 15_000 })
  })

  test('创建用户: 拿到初始密码, 并出现在列表里', async ({ page }) => {
    await openAdmin(page)
    await page.getByRole('button', { name: '创建用户' }).click()

    const modal = page.getByRole('dialog')
    await expect(modal).toBeVisible({ timeout: 15_000 })
    await page.getByPlaceholder('输入用户名').fill(NEW_USER)

    // ⚠️ antd Select 有四种错法(都实测踩过):
    //   · getByPlaceholder('选择角色') 永远 not found —— placeholder 是 span
    //   · getByRole('combobox') 命中收起态零尺寸的 input → 判 hidden
    //   · getByRole('option') 会命中 DOM 里残留的**旧下拉**(关闭时仍挂载)
    //   · 限定到可见下拉后, 选项**仍可能** hidden: rc-virtual-list 在入场动效
    //     期间还没量高度, 选项 bounding box 为 0。下拉容器可见 ≠ 选项可见。
    // 所以走键盘: 点开选择器后 rc-select 把焦点给搜索框,
    // ArrowDown + Enter 就是官方支持的"选中第一项", 绕开虚拟列表的测量与动效。
    const selector = modal.locator('.ant-select-selector').first()
    await expect(selector).toBeVisible({ timeout: 15_000 })
    await selector.click()
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Enter')
    // ⚠️ 多选 Select 选中后**不会**自动收起(antd 的既定行为)。不关掉的话,
    //   下拉会一直盖在「创建」按钮上, 表现为"按钮点不动, 提示 option 拦截点击"。
    await page.keyboard.press('Escape')
    // 选中的标志是选择器里出现了标签文本, 而不是"下拉关闭了"
    await expect(selector).toContainText(/admin|editor|viewer/, { timeout: 10_000 })

    await modal.getByRole('button', { name: /创\s*建/ }).click()

    // ⭐ 初始密码弹窗: 一次性显示, 漏了就等于账号废了
    const created = page.getByRole('dialog').filter({ hasText: '用户创建成功' })
    await expect(created).toBeVisible({ timeout: 20_000 })
    await expect(created).toContainText(/新临时密码|初始密码/, { timeout: 10_000 })

    await created.getByRole('button', { name: /知道了|确\s*定|关\s*闭/ }).first().click()

    await expect(page.getByRole('cell', { name: NEW_USER }).first()).toBeVisible({ timeout: 20_000 })
  })
})

test.describe('管理 · 团队与角色（浏览器级）', () => {
  test('团队管理页能打开', async ({ page }) => {
    await openAdmin(page, '团队管理')
    await expect(page.getByRole('button', { name: /创建团队|新建团队/ })).toBeVisible({
      timeout: 15_000,
    })
  })

  test('角色权限页列出内置角色', async ({ page }) => {
    await openAdmin(page, '角色权限')
    // admin/editor/viewer 是 rbac.py 的内置角色, 少一个就说明权限模型没初始化全。
    // ⚠️ 必须过滤 visible: 页面里存在**同名但不可见**的副本(antd Tabs 会把
    //   切走的页签留在 DOM 里, 只是隐藏), 直接 getByText().first() 会撞上那个
    //   隐藏副本, 报"元素存在却是 hidden"—— 元素在 ≠ 用户看得见。
    for (const role of ['admin', 'editor', 'viewer']) {
      await expect(
        page.getByText(role, { exact: false }).filter({ visible: true }).first(),
      ).toBeVisible({ timeout: 15_000 })
    }
  })
})

// ============================================================
// 编辑路径的字段语义 —— "提示已更新" 不等于 "改动生效了"
// ============================================================

/**
 * 用 admin token 直接问后端要某个用户的 team_id。
 *
 * ⭐ 为什么要"界面 + API"双断言:
 *   界面那层只显示团队名或 '-' —— 恰恰是"界面说已更新、库里没改"这种
 *   谎报最骗人(用户看不出发生了什么)。直接问 API 才拿得到真相:
 *   team_id 到底是 null, 还是 team_xxx。
 *
 * ⚠️ 走**页内 fetch** 而不是 page.request: 应用 token 在 localStorage,
 *   由 client.ts 手工拼 Authorization 头; page.request 不带这个头会被 401,
 *   而 401 在这里很容易被误读成"这个功能不存在"。
 */
async function fetchUserTeamId(page: Page, username: string): Promise<string | null> {
  return page.evaluate(async (name) => {
    const token = localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/admin/users', {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) throw new Error(`查用户列表失败: ${res.status}`)
    const body = await res.json()
    const u = (body.users || []).find((x: { username: string }) => x.username === name)
    if (!u) throw new Error(`用户 ${name} 不在列表里`)
    return u.team_id ?? null
  }, username)
}

/**
 * 建一个带团队的用户(走 API, 让用例专注在**编辑**路径上)。
 *
 * ⚠️ 必须先 `page.goto('/')`:
 *   页内 fetch 要读 localStorage 里的 token, 而**空白页(about:blank)是
 *   opaque origin** —— 读 localStorage 直接抛 SecurityError:
 *   "Access is denied for this document"。症状极具欺骗性:
 *   报错指向 evaluate, 看起来像"接口调不通", 真因只是"页面还没打开"。
 */
async function createUserWithTeam(
  page: Page,
  username: string,
  teamId: string,
): Promise<void> {
  await page.goto('/')
  const out = await page.evaluate(
    async ({ name, team }) => {
      const token = localStorage.getItem('vrstaff_access_token')
      const res = await fetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          username: name,
          role_ids: ['role_viewer'],
          team_id: team,
          must_change_password: false,
        }),
      })
      return { status: res.status, body: await res.text() }
    },
    { name: username, team: teamId },
  )
  expect(out.status, `建用户失败: ${out.body}`).toBe(201)
}

test.describe('管理 · 用户编辑的字段语义（浏览器级）', () => {
  test('⭐ 编辑用户清空团队: 界面提示「已更新」, 团队必须真的被清掉', async ({ page }) => {
    const username = 'e2e_clear_team_user'

    // 前置: 建一个带团队的用户。team_default 是后端 seed 的默认团队。
    await createUserWithTeam(page, username, 'team_default')

    await openAdmin(page)

    const row = page.getByRole('row').filter({ hasText: username })
    await expect(row, '用户行没渲染出来 —— 后端建成功了但列表里没有').toBeVisible({
      timeout: 20_000,
    })
    // 表格列序: 用户名 / 角色 / 团队 / 状态 / 操作 → 团队是第 3 格
    await expect(row.getByRole('cell').nth(2)).toContainText('默认团队', { timeout: 15_000 })

    // 点编辑
    await row.getByRole('button', { name: `编辑用户 ${username}` }).click({ timeout: 15_000 })
    const modal = page.getByRole('dialog').filter({ hasText: '编辑用户' })
    await expect(modal).toBeVisible({ timeout: 15_000 })

    // 清空团队 (antd allowClear 的叉)
    // ⚠️ 叉默认 opacity:0, 靠 CSS 的 :hover 才显形 —— 不先 hover 就点,
    //   Playwright 会报"element intercepts pointer events"或点到下面的输入框。
    const teamSelect = modal.getByTestId('user-edit-team')
    await expect(teamSelect).toContainText('默认团队', { timeout: 10_000 })
    await teamSelect.hover()
    const clearBtn = teamSelect.locator('.ant-select-clear')
    await expect(clearBtn, '有值却没有清空按钮 —— antd 行为变了').toBeAttached({ timeout: 10_000 })
    await clearBtn.click({ timeout: 10_000 })
    await expect(teamSelect, '点清空叉没清掉团队').not.toContainText('默认团队', {
      timeout: 10_000,
    })

    // 保存
    await modal.getByRole('button', { name: /保\s*存/ }).click({ timeout: 15_000 })
    await expect(modal).toBeHidden({ timeout: 15_000 })

    // ⭐ 界面: 团队列变成 '-'
    await expect(row.getByRole('cell').nth(2)).toHaveText('-', { timeout: 20_000 })

    // ⭐ 后端: team_id 真的被清掉了(硬断言, 不只看界面)
    const teamId = await fetchUserTeamId(page, username)
    expect(teamId, '界面说「已更新」但后端 team_id 没清掉 —— 这就是谎报').toBeNull()
  })

  test('编辑用户只改状态时, 团队不能被顺手清掉', async ({ page }) => {
    const username = 'e2e_keep_team_user'
    await createUserWithTeam(page, username, 'team_default')

    await openAdmin(page)
    const row = page.getByRole('row').filter({ hasText: username })
    await expect(row).toBeVisible({ timeout: 20_000 })

    await row.getByRole('button', { name: `编辑用户 ${username}` }).click({ timeout: 15_000 })
    const modal = page.getByRole('dialog').filter({ hasText: '编辑用户' })
    await expect(modal).toBeVisible({ timeout: 15_000 })

    // 状态改成「已禁用」
    const statusSelect = modal.getByTestId('user-edit-status')
    await statusSelect.click({ timeout: 10_000 })
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Enter')
    await expect(statusSelect).toContainText('已禁用', { timeout: 10_000 })
    // ⚠️⚠️ 这里**不能**按 Escape:
    //   单选 Select 选中后下拉会**自动收起** —— 而 Escape 此时会冒泡到 Modal,
    //   把整个弹窗关掉! 症状极具欺骗性: 报错是"「保存」按钮点不到",
    //   真实原因却是"弹窗在上一步就被自己关掉了"。
    //   (多选 Select 才需要 Escape, 因为它选中后不自动收起。)
    // 等下拉真的收完: 它的遮罩会挡住「保存」按钮的点击。
    await expect(page.locator('.ant-select-dropdown:visible')).toHaveCount(0, {
      timeout: 10_000,
    })

    await modal.getByRole('button', { name: /保\s*存/ }).click({ timeout: 15_000 })
    await expect(modal).toBeHidden({ timeout: 15_000 })

    // 状态生效
    await expect(row.getByRole('cell').nth(3)).toContainText('已禁用', { timeout: 20_000 })
    // ⭐ 团队没被顺手清掉
    await expect(row.getByRole('cell').nth(2)).toContainText('默认团队', { timeout: 15_000 })
    const teamId = await fetchUserTeamId(page, username)
    expect(teamId, '只改状态却把团队清了 —— 缺席与显式 null 没分清').toBe('team_default')
  })
})

test.describe('管理 · 团队编辑（浏览器级）', () => {
  test('创建团队 → 改名改描述 → 列表更新 → 删除', async ({ page }) => {
    const teamName = `e2e_team_${Date.now()}`
    const renamed = `${teamName}_renamed`

    await openAdmin(page, '团队管理')

    // 创建
    await page.getByRole('button', { name: /创建团队|新建团队/ }).click({ timeout: 15_000 })
    const createModal = page.getByRole('dialog').filter({ hasText: '创建团队' })
    await expect(createModal).toBeVisible({ timeout: 15_000 })
    await createModal.getByRole('textbox').first().fill(teamName)
    await createModal.getByRole('button', { name: /创\s*建/ }).click({ timeout: 15_000 })
    // ⚠️ name 必须 exact: getByRole 的 name 默认是**子串**匹配, 而
    //   renamed = teamName + '_renamed' → 用子串匹配的话, 改名之后
    //   旧名字依然"存在", 于是"改名生效"这条断言永远红(而且红得莫名其妙)。
    await expect(page.getByRole('cell', { name: teamName, exact: true }).first()).toBeVisible({
      timeout: 20_000,
    })

    // 编辑: 改名 + 改描述
    await page.getByRole('button', { name: `编辑团队 ${teamName}` }).click({ timeout: 15_000 })
    const editModal = page.getByRole('dialog').filter({ hasText: '编辑团队' })
    await expect(editModal).toBeVisible({ timeout: 15_000 })
    await editModal.getByRole('textbox').first().fill(renamed)
    await editModal.getByRole('button', { name: /保\s*存/ }).click({ timeout: 15_000 })
    await expect(editModal).toBeHidden({ timeout: 15_000 })

    // ⭐ 列表真的更新了(不是只弹了个「已更新」)
    await expect(page.getByRole('cell', { name: renamed, exact: true }).first()).toBeVisible({
      timeout: 20_000,
    })
    await expect(page.getByRole('cell', { name: teamName, exact: true })).toHaveCount(0, {
      timeout: 15_000,
    })

    // 删除
    await page.getByRole('button', { name: `删除团队 ${renamed}` }).click({ timeout: 15_000 })
    const confirm = page.getByRole('dialog').filter({ hasText: '删除团队' })
    await expect(confirm).toBeVisible({ timeout: 15_000 })
    await confirm.getByRole('button', { name: /删\s*除/ }).click({ timeout: 15_000 })
    await expect(page.getByRole('cell', { name: renamed, exact: true })).toHaveCount(0, {
      timeout: 20_000,
    })
  })
})

// ============================================================
// RBAC 本体: 权限矩阵与凭证
// ============================================================

/** 用 API 建一个角色, 返回 { roleId, name }。 */
async function createRoleViaApi(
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

/** 读回某个角色的权限 code 列表。 */
async function fetchRolePermissions(page: Page, name: string): Promise<string[]> {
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

test.describe('管理 · 角色权限矩阵（浏览器级）', () => {
  test('取消勾选一个权限 → 权限数变少, 且后端真的少了一个', async ({ page }) => {
    const roleName = `e2e_role_${Date.now()}`
    await createRoleViaApi(page, roleName, ['perm_doc_read_public', 'perm_doc_read_internal'])

    await openAdmin(page, '角色权限')

    const row = page.getByRole('row').filter({ hasText: roleName })
    await expect(row, '角色行没渲染出来').toBeVisible({ timeout: 20_000 })
    // 列序: 角色名 / 描述 / 权限数 / 操作 → 权限数是第 3 格
    await expect(row.getByRole('cell').nth(2)).toHaveText('2', { timeout: 15_000 })

    // 编辑 → 取消一个权限
    await page.getByRole('button', { name: `编辑角色 ${roleName}` }).click({ timeout: 15_000 })
    const modal = page.getByRole('dialog').filter({ hasText: '编辑角色' })
    await expect(modal).toBeVisible({ timeout: 15_000 })

    // ⚠️ 用 exact: 权限 code 之间有公共前缀(doc:read:public / doc:read:internal),
    //   子串匹配会点错框 —— 而点错框会让断言"权限数变 1"莫名其妙地不成立。
    const permLabel = modal.getByText('doc:read:internal', { exact: true })
    await expect(permLabel).toBeVisible({ timeout: 15_000 })
    await permLabel.click({ timeout: 15_000 })

    await modal.getByRole('button', { name: /保\s*存/ }).click({ timeout: 15_000 })
    await expect(modal).toBeHidden({ timeout: 15_000 })

    // ⭐ 界面的权限数真的变了
    await expect(row.getByRole('cell').nth(2)).toHaveText('1', { timeout: 20_000 })
    // ⭐ 后端也真的少了一个(不只看界面)
    const perms = await fetchRolePermissions(page, roleName)
    expect(perms.sort()).toEqual(['doc:read:public'])
  })
})

test.describe('管理 · 重置密码（浏览器级）', () => {
  /** 首登强制改密后的最终密码 —— 源码里不落任何凭据形状的固定串以外的值。 */
  const FINAL_PASSWORD = 'E2e-Final-Pass-1'

  test('重置后弹窗里的新密码真能登录, 旧密码不能', async ({ page, browser }) => {
    const username = 'e2e_reset_pwd_user'

    // 建用户, 拿到初始密码(旧密码)
    await page.goto('/')
    const oldPassword = await page.evaluate(async (name) => {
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
      if (res.status !== 201) throw new Error(`建用户失败: ${res.status} ${await res.text()}`)
      return (await res.json()).initial_password as string
    }, username)

    await openAdmin(page)
    const row = page.getByRole('row').filter({ hasText: username })
    await expect(row).toBeVisible({ timeout: 20_000 })

    await row.getByRole('button', { name: `重置密码 ${username}` }).click({ timeout: 15_000 })
    const confirm = page.getByRole('dialog').filter({ hasText: '重置密码' })
    await expect(confirm).toBeVisible({ timeout: 15_000 })
    await confirm.getByRole('button', { name: /重\s*置/ }).click({ timeout: 15_000 })

    const done = page.getByRole('dialog').filter({ hasText: '密码已重置' })
    await expect(done).toBeVisible({ timeout: 20_000 })
    const newPassword = (await done.innerText()).match(/新临时密码[:：]\s*([A-Za-z0-9]+)/)?.[1]
    expect(newPassword, '弹窗里没拿到新密码 —— 凭证没发出来, 等于没重置').toBeTruthy()
    expect(newPassword, '新密码和旧密码一样, 重置没生效').not.toBe(oldPassword)

    const baseURL = test.info().project.use.baseURL
    expect(baseURL, 'playwright 配置里没有 baseURL').toBeTruthy()

    // ⭐ 新密码真的能登录
    // ⚠️ 手工 newContext **会继承**配置里的 use.storageState —— 必须显式清空,
    //   否则这个"用户浏览器"里还带着 admin 的登录态, 压根没有登录表单,
    //   整条"登录"断言就成了摆设(而且症状极具欺骗性: 报"找不到用户名输入框")。
    const okCtx = await browser.newContext({
      baseURL,
      storageState: { cookies: [], origins: [] },
    })
    const okPage = await okCtx.newPage()
    await okPage.goto('/')
    const okUserInput = okPage.getByPlaceholder('用户名')
    await expect(okUserInput, '这个浏览器里没有登录表单 —— 登录态很可能被继承了').toBeVisible({
      timeout: 15_000,
    })
    await okUserInput.fill(username, { timeout: 20_000 })
    await okPage.getByPlaceholder('密码').fill(newPassword!, { timeout: 20_000 })
    await okPage.getByRole('button', { name: /登\s*录/ }).click({ timeout: 20_000 })

    // ⭐⭐ 重置密码会置 must_change_password=1 (SPEC §4.2), 所以登录成功后
    //   落在**首登强制改密**页, 而不是直接进名册。
    //   这一点本身就是被测语义的一部分 —— 少了它, "重置"就只是换了个密码字符串。
    const changePwdInput = okPage.getByPlaceholder('初始密码 (管理员给您的)')
    await expect(changePwdInput, '重置后应进首登强制改密页').toBeVisible({ timeout: 20_000 })
    await changePwdInput.fill(newPassword!, { timeout: 20_000 })
    await okPage.getByPlaceholder('新密码 (至少 6 个字符)').fill(FINAL_PASSWORD, {
      timeout: 20_000,
    })
    await okPage.getByRole('button', { name: '修改密码并登录' }).click({ timeout: 20_000 })
    await expect(okPage.getByTestId('employee-card-finance')).toBeVisible({ timeout: 30_000 })
    await okCtx.close()

    // ⭐ 旧密码不能登录
    const badCtx = await browser.newContext({
      baseURL,
      storageState: { cookies: [], origins: [] },
    })
    const badPage = await badCtx.newPage()
    await badPage.goto('/')
    const badUserInput = badPage.getByPlaceholder('用户名')
    await expect(badUserInput).toBeVisible({ timeout: 15_000 })
    await badUserInput.fill(username, { timeout: 20_000 })
    await badPage.getByPlaceholder('密码').fill(oldPassword, { timeout: 20_000 })
    await badPage.getByRole('button', { name: /登\s*录/ }).click({ timeout: 20_000 })
    // 登录失败 → 错误提示出现, 且仍停在登录页
    await expect(badPage.getByRole('alert')).toBeVisible({ timeout: 20_000 })
    await expect(badPage.getByRole('button', { name: /登\s*录/ })).toBeVisible({ timeout: 10_000 })
    await badCtx.close()
  })
})

