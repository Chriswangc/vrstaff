/**
 * ============================================================
 * numberTruth.spec.ts — 界面上的数字必须是真的（浏览器级 · 批次 8-U）
 * ============================================================
 *
 * 缺陷背景 (2026-10-31 批次 8-U):
 *
 *   界面上每个数字都必须指向一个**后端算出来的真值**，而不是
 *   「这一页有几条」拿来当总数，也不是写死的字面量。8-U 实测 5 条：
 *
 *     ① 办公室抽屉标题写「任务 (20)」—— 那 20 是 recent_tasks 这一**页**
 *        的长度（真实 137 条）⇒ 一句关于现实的假话。
 *     ② 「N 名员工正在执行任务」把**等审批**的人算成在忙 ⇒ 与办公室页
 *        「等审批」互相打架（口径分裂 ⇒ 两处都在说谎）。
 *     ③ 图谱抽屉「关联节点 (50)」—— 那个 50 是 LIMIT 50 的**截顶**。
 *     ④ active_task_count 被 limit 封顶。
 *     ⑤ 编排页标题写死「真实 22 节点快照 · 7 岗位」⇒ 拓扑一改，
 *        界面就在说一件**已经不成立**的事。
 *
 * ⭐⭐ 为什么这三条必须**在浏览器里**验:
 *   · ①③⑤ 的形态是「**同一屏里**两处数字对不上」——
 *     只有真浏览器同时拿到标题文本与画布 DOM 才比得出来；
 *     单测里这两者不在一个渲染树里。
 *   · ② 的形态是「后端给的 status 与 work_state **不一致**时，
 *     前端必须认 work_state」—— 这要求真实走一遍名册 → store → FAB。
 *
 * ⭐⭐⭐ 拦截路由**必须用 URL 判定函数, 绝不能用 glob**:
 *   `page.route` 传一个"任意前缀 + /api/employees"的 glob 会**误伤 vite
 *   的源码模块**（http://localhost:PORT/src/api/employees.ts 也是
 *   "/api/employees"!）⇒ 那个模块请求被 fulfill 成 JSON ⇒ 前端模块图
 *   当场断掉 ⇒ 外壳永远不挂, **所有**用例在第一步就红 ——
 *   症状像"登录态坏了", 真因在拦截规则。
 *   ⇒ 只按 `pathname` 判（源码路径 /src/api/employees.ts 落选）。
 *
 * ⭐ 断言纪律:
 *   · 断言的是**效果**（界面上那个数 == 另一个独立来源算出的数），
 *     不是"源码里出现了某个字面量"。
 *   · **正对照必须有**：第 3 条专门验"真的在跑的人**要**被算进去" ——
 *     否则一个"永远显示暂无"的改动也能让第 2 条全绿。
 *   · **防空跑假绿**：断言前先确认锚点真的存在（count > 0 / 文本非空），
 *     否则"一条都没匹配到"会被读成"通过"。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 120_000 })

/** 让 admin 的页面挂上应用外壳。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/**
 * ⭐⭐⭐ 断言必须**限定在画布里**（而不是整页）。
 *
 * 画布 = antd `Content` 上的 `.view-enter`，左栏在它**外面**。
 * ⇒ 整页定位器会出现 strict mode violation（同一个文案在多处出现），
 *   而且"不该出现"的类断言会**假红**（别的挂件失败也算数）。
 */
function canvas(page: Page) {
  return page.locator('.view-enter')
}

/**
 * ⭐⭐⭐ 让某个 API 端点返回一个**自定义载荷** (200)。
 *
 * ⚠️ 只按 pathname 判（见文件头）—— glob 会把 vite 的源码模块一起拦掉。
 */
async function fulfillApi(page: Page, pathname: string, body: unknown): Promise<void> {
  await page.route(
    (url) => url.pathname === pathname,
    async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(body),
      })
    },
  )
}

/** 名册里的一名员工。 */
function rosterEmployee(workState: string, status: 'busy' | 'idle', employeeId = 'ops') {
  return {
    employee_id: employeeId,
    display_name: '运营专员',
    title: '运营专员',
    node: '运营专员',
    handoff_targets: [],
    description: '日常运营',
    avatar: 'ops',
    // ⚠️⚠️ **旧**口径: 有非终态任务就是 busy（等审批也算）。
    status,
    // ⭐ **新**口径: 精确工作态（后端与办公室同一个判据）。
    work_state: workState,
    stats: { active: 1, done_7d: 0, failed_7d: 0, window_days: 7 },
    mcp_servers: [],
    capabilities: [],
    duties: [],
  }
}

test.describe('界面上的数字必须是真的（浏览器级 · 8-U）', () => {
  test('⭐⭐⭐ 编排页标题里的节点数/岗位数 == 画布上真实渲染出来的数', async ({ page }) => {
    await openApp(page)
    await gotoView(page, 'orchestration')
    await expect(page.getByTestId('dag-canvas')).toBeVisible({ timeout: 30_000 })

    // ⭐ 标题文本:「… · 真实 N 节点快照（画布另含 M 个入口标记） · K 岗位」
    // ⭐⭐ 8-W: 用会**重试**的 poll 解析 —— 标题里的数是异步渲染的,
    //   "读一次就判"在负载重时会读到还没填的壳 ⇒ 假红。
    // ⭐⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-04): 标题现在分说**真节点**与
    //   **入口标记** ⇒ 断言必须按同一口径拆开比, 否则"标题说 20、画布画 22"
    //   会被读成"界面自相矛盾"(其实 2 个是 __start__/__end__ 入口标记)。
    let titleNodes = -1
    let titleEntries = -1
    let titleEmployees = -1
    await expect
      .poll(
        async () => {
          const text = await canvas(page).innerText()
          const m = text.match(/真实 (\d+) 节点快照（画布另含 (\d+) 个入口标记） · (\d+) 岗位/)
          titleNodes = m ? Number(m[1]) : -1
          titleEntries = m ? Number(m[2]) : -1
          titleEmployees = m ? Number(m[3]) : -1
          return titleNodes >= 0 && titleEmployees >= 0
        },
        { timeout: 20_000, message: '编排页标题里没有「真实 N 节点快照（画布另含 M 个入口标记） · K 岗位」⇒ 断言锚点漂移了' },
      )
      .toBe(true)

    // ⭐⭐ 独立来源: **画布上真正渲染出来的**节点数（DOM, 不是投影）。
    const renderedNodes = await page.locator('[data-testid^="dag-node-"]').count()
    const renderedEmployees = await page.locator('[data-node-type="employee"]').count()
    const renderedEntries = await page.locator('[data-node-type="entry"]').count()

    expect(renderedNodes, '画布上一个节点都没渲染 ⇒ 前置条件不成立').toBeGreaterThan(0)
    expect(
      titleNodes + titleEntries,
      `标题说 ${titleNodes} 真节点 + ${titleEntries} 入口标记, 画布上画了 ${renderedNodes} 个 ⇒ 标题在说一件不成立的事`,
    ).toBe(renderedNodes)
    expect(
      titleEntries,
      `标题说 ${titleEntries} 个入口标记, 画布上 ${renderedEntries} 个是 entry ⇒ 口径对不上`,
    ).toBe(renderedEntries)
    expect(
      titleEmployees,
      `标题说 ${titleEmployees} 个岗位, 画布上有 ${renderedEmployees} 个员工节点 ⇒ 口径对不上`,
    ).toBe(renderedEmployees)
  })

  test('⭐⭐⭐ 只有等审批任务的人 ⇒ 不许说「有人在执行任务」', async ({ page }) => {
    // ⭐ 等审批的人: 旧口径 status=busy, 新口径 work_state=awaiting_approval。
    //   ⇒ 前端必须认 work_state（办公室页明明写着「等审批」, 不是「在忙」）。
    //
    // ⭐⭐⭐ 8-V 修正: 夹具里**必须再放一个真在跑的人**。
    //   原来只放一个「等审批」的人 ⇒ 加载完成后的文案是「暂无员工在执行任务」,
    //   而**还没加载完**时的文案**一字不差**也是这句
    //   (employees 为空 ⇒ 落到同一个兜底分支)
    //   ⇒ 断言无法区分「数据到了」与「数据还没到」
    //   ⇒ 那条守卫可以在**数据根本没到**的时候就绿 ⇒ **空跑**。
    //   ⇒ 放一个 running 的人 ⇒ 加载后的文案变成「1 名员工正在执行任务」
    //   ⇒ 用**会重试**的断言等它 ⇒ 等到即证明「数据已应用」。
    //
    // ⚠️ 为什么不能继续用「读一次」的 textContent():
    //   那是**读一次** ⇒ 读到中间态就判 ⇒ 在负载重时是**假红**
    //   (与 8-U 记的「断言异步到位的值必须用会重试的断言」同款)。
    await fulfillApi(page, '/api/employees', {
      employees: [
        rosterEmployee('awaiting_approval', 'busy'),
        rosterEmployee('running', 'busy', 'fin'),
      ],
    })
    await openApp(page)

    const sr = page.locator('[data-testid="message-dock"] .msgdock-sr')
    // ⭐⭐⭐ **精确**文本: 1 名(不是 2 名) ⇒ 等审批的那位没被算成"正在执行"。
    //   口径若退回 status==='busy' ⇒ 这里会是「2 名员工正在执行任务」⇒ 红。
    await expect(
      sr,
      '等审批任务的人被算成「正在执行任务」⇒ 口径分裂（办公室页写的是「等审批」）',
    ).toHaveText('1 名员工正在执行任务', { timeout: 30_000 })
  })

  test('⭐⭐ 真的在执行的人**要**被算进去（正对照）', async ({ page }) => {
    await fulfillApi(page, '/api/employees', {
      employees: [rosterEmployee('running', 'busy')],
    })
    await openApp(page)

    const sr = page.locator('[data-testid="message-dock"] .msgdock-sr')
    // ⭐ 会重试的断言: 等到"数据已应用"的文案为止
    //   (读一次的话可能读到还没加载时的「暂无员工在执行任务」⇒ 假红)。
    await expect(
      sr,
      '真的在执行的人没被算进去 ⇒ 口径收得太紧也是错',
    ).toHaveText('1 名员工正在执行任务', { timeout: 30_000 })
  })
})
