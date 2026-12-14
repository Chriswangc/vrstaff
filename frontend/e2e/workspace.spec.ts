/**
 * ============================================================
 * workspace.spec.ts — 虚拟员工 · 员工工作台三页签（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   员工工作台有**三个页签**（对话 / 任务 / 动作账本）, 但改动之前:
 *     · e2e/nav.ts 根本没有 workspace 这个视图分支(它只能从左栏点员工进)
 *     · 浏览器级只验过"进了某个员工的工作台"(shell.spec.ts / identity.spec.ts)
 *     · **三个页签在浏览器里从来没被点过** —— 任务页签的计数、动作账本的
 *       空态/内容、换员工时页签状态会不会串, 一条都没人守
 *   ⇒ 数字员工模块里"唯一能体现这个员工在干活"的那块界面, 零浏览器覆盖。
 *
 * ⚠️ 断言纪律:
 *   · 岗位名/员工名**从后端取** (/api/employees), 不写死"财务专员"这种文案
 *     —— 文案迭代不该让用例变成"永远找不到人"的假红
 *   · 任务计数**与后端交叉核对**(页签上的数字 ↔ /api/tasks 的条数),
 *     两个独立来源, 不是断言自己
 *   · 页签用 role=tab 定位, 不靠 class 名
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 120_000 })

interface EmployeeItem {
  employee_id: string
  display_name: string
  title: string
}
interface TaskItem {
  task_id: string
  employee_id: string
  title: string
  status: string
}

/** 进虚拟员工模块, 等左栏的工位组渲染出来。 */
async function openWorkforce(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoModule(page, 'workforce')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 10_000 })
}

/** 点左栏里的某个员工 → 进他的工作台。 */
async function openEmployeeWorkspace(page: Page, employeeId: string): Promise<void> {
  // ⚠️⚠️ 必须**先落到应用里**:
  //   默认 page fixture 的起点是 `about:blank` —— 左栏根本不存在,
  //   于是 gotoModule 里的 click 一路等到**整条用例**超时(实测 2 分钟),
  //   症状是"这条用例很慢", 真因却是"我在一个还没打开的页面上找入口"。
  //   ⇒ 复用 openWorkforce(它负责 goto + 等左栏), 别自己重写导航。
  await openWorkforce(page)

  // ⚠️⚠️ 必须**先等元素出现**再点:
  //   Playwright 的 action 默认**没有超时**(只有 expect 有), 于是
  //   "名册还没渲染出这个员工"会让 click 一直等到整条用例超时(实测 2 分钟),
  //   症状是"这条用例很慢", 真因却是"我没等它出现"。
  const railItem = page.getByTestId(`rail-employee-${employeeId}`)
  await expect(railItem, `左栏没出现员工 ${employeeId} —— 名册可能还没加载`).toBeVisible({
    timeout: 30_000,
  })
  await railItem.click()
  await expect(page.getByRole('tab', { name: '对话' })).toBeVisible({ timeout: 30_000 })
}

/** 拿名册 (取两个不同的员工, 用来做"换人"断言)。 */
async function roster(request: APIRequestContext): Promise<EmployeeItem[]> {
  const data = await apiGet<{ employees: EmployeeItem[] }>(request, '/api/employees')
  return data.employees ?? []
}

test.describe('员工工作台 · 三页签（浏览器级）', () => {
  test('⭐ 从左栏进工作台 → 三个页签都在(对话 / 任务 / 动作账本)', async ({ page, request }) => {
    const employees = await roster(request)
    expect(employees.length, '名册是空的 —— 没有可测的员工').toBeGreaterThan(1)

    await openWorkforce(page)
    const item = page.getByTestId(`rail-employee-${employees[0].employee_id}`)
    // ⚠️ 先等它出现再点(action 默认无超时 ⇒ 直接点会一路等到用例超时)
    await expect(item, '左栏没出现名册里的员工').toBeVisible({ timeout: 30_000 })
    await item.click()

    // 页签用 role=tab 定位(antd Tabs)。任务页签的标签带计数, 所以用前缀正则。
    await expect(page.getByRole('tab', { name: '对话' })).toBeVisible({ timeout: 30_000 })
    await expect(page.getByRole('tab', { name: /^任务 \(/ })).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('tab', { name: '动作账本' })).toBeVisible({ timeout: 10_000 })
  })

  test('⭐ 任务页签的计数与后端一致(两个独立来源交叉核对)', async ({ page, request }) => {
    const employees = await roster(request)
    const target = employees[0]

    await openEmployeeWorkspace(page, target.employee_id)

    // ⭐ 第二个独立来源: 后端这个员工名下的任务**总数**
    //   (8-L: 端点现在下发 total —— 一页的条数不是总数)
    const backend = await apiGet<{ tasks: TaskItem[]; total: number; active_total: number }>(
      request,
      `/api/tasks?employee_id=${encodeURIComponent(target.employee_id)}`,
    )
    // ⭐⭐ 8-W: 页签上的计数是**异步到位**的 (任务列表回来之后才写进去) ——
    //   读一次就判会拿到「任务 (0)」⇒ **假红**。⇒ 用会重试的 poll 判。
    // ⭐ 必须对 **total**, 不能对 tasks.length ——
    //   tasks.length 就是"这一页有几条", 拿它验页签等于拿自己验自己:
    //   只要数据超过 limit, 两者会一起封顶在同一个数上, 错得一模一样。
    let shown = -1
    await expect
      .poll(
        async () => {
          const tabText = (await page.getByRole('tab', { name: /^任务 \(/ }).innerText()) || ''
          const n = Number(tabText.match(/\((\d+)\)/)?.[1])
          shown = Number.isNaN(n) ? -1 : n
          return shown
        },
        { timeout: 20_000, message: '任务页签的计数一直没解析出来' },
      )
      .toBe(backend.total)

    // 切进任务页签, 数字必须在**正文里**也出现一次(不是只在标签上)
    await page.getByRole('tab', { name: /^任务 \(/ }).click()
    const panel = page.locator('.ant-tabs-tabpane-active')
    await expect(panel).toBeVisible({ timeout: 10_000 })
    if (shown === 0) {
      // 空态必须明确(不是白屏), 否则用户分不清"没任务"与"页面坏了"
      await expect(panel).toContainText(/还没有交办过任务|共 0 个任务/, { timeout: 10_000 })
    } else {
      await expect(panel).toContainText(`共 ${shown} 个任务`, { timeout: 10_000 })
    }
  })

  test('⭐ 动作账本页签: 有内容就渲染, 没内容也给明确空态(不是白屏)', async ({ page, request }) => {
    const employees = await roster(request)
    await openEmployeeWorkspace(page, employees[0].employee_id)

    await page.getByRole('tab', { name: '动作账本' }).click()
    const panel = page.locator('.ant-tabs-tabpane-active')
    await expect(panel).toBeVisible({ timeout: 15_000 })

    // 空态文案不写死: 只要求"有话可说" —— 面板里有可见文本, 且不是
    // 一片空白。断言"面板文本非空"比断言具体某句文案更抗迭代。
    // ⭐⭐ 8-W: 改成会重试的断言(面板内容是异步写进来的)
    await expect(
      panel,
      '动作账本页签是空的 —— 用户分不清"没动作"与"页面坏了"',
    ).not.toBeEmpty({ timeout: 20_000 })
  })

  test('⭐ 换另一个员工 → 工作台真的换人(不是残留上一个人的)', async ({ page, request }) => {
    const employees = await roster(request)
    expect(employees.length, '名册里不足两个员工').toBeGreaterThan(1)
    const [first, second] = employees

    await openEmployeeWorkspace(page, first.employee_id)
    await expect(page.locator('h1')).toContainText(first.display_name, { timeout: 15_000 })

    const secondItem = page.getByTestId(`rail-employee-${second.employee_id}`)
    await expect(secondItem, '左栏没出现第二个员工').toBeVisible({ timeout: 30_000 })
    await secondItem.click()
    // ⭐ 断言落在**后端给的**展示名上 —— 不是写死某句文案
    await expect(page.locator('h1')).toContainText(second.display_name, { timeout: 15_000 })
    await expect(
      page.locator('h1'),
      '换员工后工作台还显示上一个人的名字 —— 身份串了',
    ).not.toContainText(first.display_name)
  })

  test('⭐ 页签切换不丢员工上下文(切回对话页签还是这个员工)', async ({ page, request }) => {
    const employees = await roster(request)
    const target = employees[0]

    await openEmployeeWorkspace(page, target.employee_id)
    await page.getByRole('tab', { name: '动作账本' }).click()
    await expect(page.locator('.ant-tabs-tabpane-active')).toBeVisible({ timeout: 10_000 })

    await page.getByRole('tab', { name: '对话' }).click()
    // 头部还在(没被页签切换冲掉), 且还是同一个员工
    await expect(page.locator('h1')).toContainText(target.display_name, { timeout: 10_000 })
    // 对话页签里必须有输入框 —— "切回对话"不等于"能说话"
    await expect(
      page.locator('.ant-tabs-tabpane-active textarea').first(),
      '切回对话页签后没有输入框',
    ).toBeVisible({ timeout: 15_000 })
  })
})
