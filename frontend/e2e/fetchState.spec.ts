/**
 * ============================================================
 * fetchState.spec.ts — 「取不到」必须显示成「取不到」（浏览器级）
 * ============================================================
 *
 * 缺陷背景 (2026-10-31 批次 8-T):
 *
 *   「列表为空」有两种**截然不同**的原因 ——
 *     · 真的没有 (这个员工确实没交办过任务)
 *     · 没取到   (请求挂了 / 后端降级了)
 *   把它们渲染成同一句话, 就是在**说谎**:
 *
 *   ① ⭐⭐⭐ 名册取不到 ⇒ 显示「名册还没有员工。」+「员工由后端 profile 声明注册」
 *      ⇒ 用户以为系统里一个员工都没有, 于是去**改配置/加模块** ——
 *      而真相只是这次请求挂了 (见 components/EmployeesRoster.tsx 的 phase 分支)。
 *
 *   ② ⭐⭐⭐ 扩展源取不到 ⇒ antd Table 落回**默认的「暂无数据」**
 *      ⇒ 用户以为一个扩展源都没配 (内置 WeKnora + 6 个 demo MCP server 都在),
 *      于是去重建整个 MCP 接入。
 *
 *   ③ ⭐⭐⭐ 观测账本降级 ⇒ 后端吞异常返回**全 0** ⇒ 界面显示
 *      「运行数 0」「LLM 调用 0」, 配了单价还显示「¥0.00」
 *      ⇒ 一次 SQLite 故障被读成「我们没花钱」—— 而这个面板的**全部用途**
 *        就是控成本, 它给的假象恰恰是最贵的那个。
 *
 * ⭐⭐ 为什么必须**在浏览器里**验 (而不是只靠 vitest):
 *   「失败态被渲染成空态」这件事, 在**单元测试里看不见** ——
 *   组件拿到空数组时, 它根本不知道这个空数组是"真的没有"还是"请求挂了"。
 *   区别只存在于**请求是否失败**这一层 ⇒ 必须真的让请求失败一次。
 *
 * ⭐⭐⭐ 拦截路由**必须用 URL 判定函数, 绝不能用 glob**:
 *   `page.route` 传一个"任意前缀 + /api/extensions"的 glob 会**误伤 vite 的源码模块** ——
 *   vite dev server 把源码模块放在同一个命名空间里:
 *     http://localhost:13280/src/api/extensions.ts   ← 也是 "/api/extensions"!
 *   那个模块请求被 fulfill 成 JSON ⇒ 前端**模块图当场断掉**
 *   ⇒ 症状极具欺骗性: 外壳永远不挂, **所有**用例在第一步就红,
 *     看起来像"登录态坏了", 真因却在拦截规则。
 *   ⇒ 只按 `pathname` 判 (源码路径 /src/api/extensions.ts 落选)。
 *
 * ⭐ 断言纪律:
 *   · 断言的是**效果** —— 「失败时界面上有『取不到』, 且**没有**『还没有…』」,
 *     而不是"源码里出现了某个字符串"。
 *   · **正对照必须有**: 第 4 条用例专门验"真的没有时空态照常出现" ——
 *     否则一个把所有空态都改成「取不到」的改动也能让前三条全绿。
 *   · **防空跑假绿**: 断言前先确认锚点真的存在 (count > 0),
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
 * ⭐⭐⭐ 让某个 API 端点**失败**。
 *
 * ⚠️ 只按 pathname 判 (见文件头): 绝不用 glob ——
 *   glob 会把 vite 的源码模块 (`/src/api/<name>.ts`) 一起拦掉,
 *   那个模块请求被 fulfill 成 JSON ⇒ 前端模块图断掉 ⇒ 全场第一步就红。
 */
async function failApi(page: Page, pathname: string, status = 500): Promise<void> {
  await page.route(
    (url) => url.pathname === pathname,
    async (route) => {
      await route.fulfill({
        status,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'E2E 注入的故障' }),
      })
    },
  )
}

/** 让某个 API 端点返回一个**自定义载荷** (200)。 */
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

/**
 * ⭐⭐⭐ 断言必须**限定在画布里**（而不是整页）。
 *
 * 为什么 (8-T 手工变红自证 M4 顺带抓到的):
 *   `page.getByTestId('fetch-notice')` 是**整页**查找 ——
 *   而「取不到」的提示不止画布里会有: 左栏「文档」分组也挂同一套提示
 *   (`DocumentRailGroup`, 8-T 的消费点之一)。
 *   ⇒ 一旦页面上出现**第二个**失败提示, 这条断言就变成
 *   **strict mode violation**（"resolved to 2 elements"）——
 *   红是红了, 但**红因指错了方向**（看起来像"这条用例坏了"）。
 *   ⇒ 更糟的是"任务台不该是失败态"那条: 它断言的是**整页**
 *     `[data-phase="error"]` 计数为 0 ⇒ 任何**别的**挂件失败都会让它**假红**。
 *
 * ⇒ 画布 = antd `Content` 上的 `.view-enter`（App.tsx）, 左栏在它**外面**
 *   ⇒ 限定到画布 ⇒ 断言只对"这个视图"说话。
 */
function canvas(page: Page) {
  return page.locator('.view-enter')
}

/**
 * ⭐⭐ 后端**降级**时返回的 trace 汇总载荷 (形状照抄
 *   backend/app/observability/tracer.py::aggregate_traces 的 except 分支)。
 *
 * ⚠️⚠️ `priced: true` 是**故意**的:
 *   真实降级路径里 cost 来自 `cost_summary(0, 0)`, 而单价是不是配了取决于部署配置 ——
 *   单价没配时 formatCost 返回「未配置单价」, **它会把「¥0.00」挡在前面**,
 *   于是"没修好时应该显示 ¥0.00"这个断言就**空跑了** (永远看不到 ¥0.00)。
 *   ⇒ 这里显式置 priced=true, 让"不修 ⇒ 显示 ¥0.00"这条路径**真的可达**。
 */
const DEGRADED_SUMMARY = {
  degraded: true,
  runs: 0,
  window_days: 7,
  avg_node_ms: 0,
  avg_llm_ms: 0,
  tokens_in: 0,
  tokens_out: 0,
  errors: 0,
  llm_calls: 0,
  llm_calls_exact: 0,
  llm_calls_estimated: 0,
  cost: {
    currency: 'CNY',
    priced: true,
    input_price_per_million: 2,
    output_price_per_million: 8,
    estimated_total: 0,
  },
  citation_cited: 0,
  citation_unknown: 0,
  citation_total: 0,
  citation_compliance_rate: null,
  hallucination_citation_rate: null,
}

/** 后端降级时按节点聚合的成本账目 (形状照抄 aggregate_llm_cost 的 except 分支)。 */
const DEGRADED_BREAKDOWN = {
  degraded: true,
  days: 30,
  rows: [],
  totals: { calls: 0, tokens_in: 0, tokens_out: 0, duration_ms: 0, estimated_cost: 0 },
}

test.describe('「取不到」必须显示成「取不到」（浏览器级）', () => {
  test('⭐⭐⭐ 名册取不到 ⇒ 显示「取不到」, 不是「名册还没有员工。」', async ({ page }) => {
    await failApi(page, '/api/employees')
    await openApp(page)
    await gotoView(page, 'employees')

    // ⭐ 失败态必须以**共享层的失败相位**呈现 (data-phase 是守卫锚点)
    const notice = canvas(page).getByTestId('fetch-notice')
    await expect(notice, '名册取到了但没有失败提示 ⇒ 失败被渲染成了别的东西').toBeVisible({
      timeout: 30_000,
    })
    await expect(notice).toHaveAttribute('data-phase', 'error')

    // ⭐⭐ 效果断言: **空态措辞不许出现**。
    //   只断言"出现了取不到"是不够的 —— 那种守卫在"取不到 + 还没有…"同时出现时也绿。
    //   ⭐⭐ 8-W: 改成会重试的断言(别再"读一次整页文本再判")
    //   ⭐⭐⭐ 8-W 实测踩到: 这两条断言**必须限定在画布里**, 不能查整页。
    //   antd 的 `<Empty>` 组件的 SVG 里带一个 `<title>暂无数据</title>`
    //   (antd/es/empty/simple.js: `<title>{locale.description}</title>`,
    //    zh_CN 的 locale.description 就是「暂无数据」)
    //   ⇒ **页面上任何一个 `<Empty>` 都会把「暂无数据」塞进 textContent**
    //   ⇒ 而左栏的「会话列表为空」「文档列表为空」两个**合法**空态就是 `<Empty>`
    //   ⇒ 查整页 ⇒ 这条断言守的其实是"页面上一个 Empty 都没有",
    //     而不是"那个表格的失败没被渲染成空态" ⇒ **假红**。
    //   ⇒ 限定到画布 (.view-enter) ⇒ 断言只对"这个视图"说话。
    await expect(
      canvas(page),
      '名册取不到时出现了「名册还没有员工」⇒ 失败被说成了"没有"',
    ).not.toContainText('名册还没有员工', { timeout: 20_000 })
    await expect(
      canvas(page),
      '名册取不到时出现了 antd 默认的「暂无数据」',
    ).not.toContainText('暂无数据', { timeout: 20_000 })
  })

  test('⭐⭐⭐ 扩展源取不到 ⇒ 显示「取不到」, 不是「还没有配置扩展源。」', async ({ page }) => {
    await failApi(page, '/api/extensions')
    await openApp(page)
    await gotoView(page, 'extensions')

    const notice = canvas(page).getByTestId('fetch-notice')
    await expect(notice, '扩展源取到了但没有失败提示 ⇒ 失败被渲染成了空表').toBeVisible({
      timeout: 30_000,
    })
    await expect(notice).toHaveAttribute('data-phase', 'error')

    // ⭐⭐ 8-W: 改成会重试的断言
    // ⭐⭐⭐ 8-W 实测踩到: 限定在**画布**里 —— 整页断言会被左栏的合法 `<Empty>`
    //   （其 SVG 的 `<title>` 就是「暂无数据」）误伤 ⇒ 详见上面那条的说明。
    await expect(
      canvas(page),
      '扩展源取不到时出现了「还没有配置扩展源」⇒ 失败被说成了"没配"',
    ).not.toContainText('还没有配置扩展源', { timeout: 20_000 })
    // ⭐ antd Table 不接管 emptyText 时的**默认**文案 —— 它本身就是一句关于现实的断言
    await expect(
      canvas(page),
      '扩展源取不到时出现了 antd 默认的「暂无数据」',
    ).not.toContainText('暂无数据', { timeout: 20_000 })
  })

  test('⭐⭐⭐ 观测账本降级 ⇒ 数字是「—」, 不是 0 / ¥0.00', async ({ page }) => {
    await fulfillApi(page, '/api/traces/summary', DEGRADED_SUMMARY)
    await fulfillApi(page, '/api/traces/cost', DEGRADED_BREAKDOWN)
    await openApp(page)
    await gotoView(page, 'observability')

    // ⭐ 降级时必须**说出来** —— 数字全变 "—" 而没有说明, 用户会以为"一直是 0"
    const notice = canvas(page).getByTestId('fetch-notice')
    await expect(notice, '账本降级了但没有降级提示').toBeVisible({ timeout: 30_000 })
    await expect(notice).toHaveAttribute('data-phase', 'degraded')

    // ⭐⭐ 关键格: 「运行数」必须是 "—" 而不是 0
    await expect(
      page.getByTestId('trace-metric-value-runs'),
      '降级时「运行数」显示成了 0 ⇒ 故障被读成了"我们一次都没跑过"',
    ).toHaveText('—')
    await expect(
      page.getByTestId('trace-metric-value-llm_calls'),
      '降级时「LLM 调用」显示成了 0 ⇒ 故障被读成了"我们没花过钱"',
    ).toHaveText('—')

    // ⭐⭐⭐ FinOps 账单页签: 「¥0.00」是最贵的那句谎 ——
    //   面板的全部用途就是控成本, 故障期的"我们没花钱"假象最致命。
    await page.getByText('FinOps 账单', { exact: true }).click()
    const costNotice = canvas(page).getByTestId('fetch-notice')
    await expect(costNotice, 'FinOps 面板降级了但没有降级提示').toBeVisible({ timeout: 30_000 })
    await expect(costNotice).toHaveAttribute('data-phase', 'degraded')

    // ⭐⭐ 8-W: 改成会重试的断言
    await expect(
      page.locator('body'),
      '降级时出现了「¥0.00」⇒ 一次故障被读成了"我们没花钱"',
    ).not.toContainText('¥0.00', { timeout: 20_000 })
    // ⭐ 成本格本身也必须是 "—" —— 降级时**成本表整个不渲染**, 所以「估算成本」
    //   只剩指标标签这一处 (若表格在, 它的列头也叫「估算成本」⇒ 锚点就有歧义了)。
    const costLabels = page.getByText('估算成本', { exact: true })
    await expect(costLabels, '「估算成本」出现了多处 ⇒ 断言锚点有歧义').toHaveCount(1)
    const costCell = costLabels.locator('..')
    await expect(costCell, 'FinOps 面板的「估算成本」格没渲染出来 ⇒ 断言锚点漂移了').toBeVisible({
      timeout: 20_000,
    })
    await expect(costCell, '降级时「估算成本」显示成了金额').toHaveText(/^估算成本\s*—$/)
  })

  test('⭐⭐ 真的没有 ⇒ 空态照常出现, 不出现「取不到」（正对照）', async ({ page }) => {
    // ⭐ 反向: 后端**成功**返回空名册 ⇒ 界面必须说"名册还没有员工",
    //   而且**不许**说"取不到" —— 否则"把空态一起改成取不到"的改动也能让上面三条全绿。
    await fulfillApi(page, '/api/employees', { employees: [] })
    await openApp(page)
    await gotoView(page, 'employees')

    await expect(
      page.getByText('名册还没有员工', { exact: false }),
      '真的没有员工时空态措辞不见了 ⇒ 空态被误改成了失败态',
    ).toBeVisible({ timeout: 30_000 })

    await expect(
      canvas(page).locator('[data-phase="error"]'),
      '真的没有员工时却显示了失败相位 ⇒ 空态与失败态被搞反了',
    ).toHaveCount(0)
  })

  test('⭐⭐⭐ 错误分域: 名册取不到, 任务台不受影响（不串台）', async ({ page }) => {
    await failApi(page, '/api/employees')
    await openApp(page)
    await gotoView(page, 'employees')

    // 先确认名册**确实**失败了 (否则后面的"没串台"是空跑)
    await expect(
      canvas(page).locator('[data-phase="error"]').first(),
      '名册没有进入失败态 ⇒ 前置条件不成立',
    ).toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 换到任务台 —— 它读的是**另一个**错误字段 (tasksError), 不该被名册的失败染成失败态
    await gotoView(page, 'tasks')

    await expect(
      canvas(page).locator('[data-phase="error"]'),
      '名册失败把任务台也染成了「取不到」⇒ 两个作用域共用了一个错误字段',
    ).toHaveCount(0)

    // ⭐ 徽标必须显示**真数字**, 不是 "—" (显示 "—" 说明它也认为取不到)
    const badge = page.getByText(/任务台 \(/)
    await expect(badge, '任务台徽标没渲染出来 ⇒ 断言锚点漂移了').toHaveCount(1, { timeout: 30_000 })
    await expect(badge, '任务台徽标显示成了「—」⇒ 它误用了名册的失败状态').toHaveText(/任务台 \(\d+\)/)
  })

  // ============================================================
  // 批次 8-Y: 主管首页 (chief) —— 团队速览的降级语义
  // ============================================================

  test('⭐⭐⭐ 主管首页 · 团队速览取不到 ⇒ 说「取不到」, 不是"整块静默消失"', async ({ page }) => {
    await failApi(page, '/api/employees')
    await openApp(page)
    await gotoView(page, 'chief')

    // ⭐ 失败态必须以**共享层的失败相位**呈现 (data-phase 是守卫锚点)
    const notice = canvas(page).getByTestId('fetch-notice')
    await expect(
      notice,
      '主管首页的团队速览取不到却没有失败提示 ⇒ 那一节**静默消失**了',
    ).toBeVisible({ timeout: 30_000 })
    await expect(notice).toHaveAttribute('data-phase', 'error')

    // ⭐⭐⭐ 关键格: 那一节**必须在** ——
    //   以前是 `{employees.length > 0 && …}` ⇒ 接口一挂整块消失,
    //   页面上既没有「取不到」也没有「没有」⇒ 沉默的失败:
    //   用户连"有团队这一节"都不知道, 更不知道是接口挂了。
    await expect(
      canvas(page).getByTestId('chief-team-section'),
      '取不到时主管首页连"团队"这一节都没了 ⇒ 失败被藏起来了',
    ).toBeVisible({ timeout: 20_000 })

    // ⭐⭐⭐ 关键格: **不许**渲染成员卡 —— 那会让人以为"团队是空的"
    await expect(
      canvas(page).locator('[data-testid^="chief-member-"]'),
      '取不到时仍渲染了成员卡 ⇒ 用户会以为团队是空的',
    ).toHaveCount(0)

    // ⭐ 也不许落回 antd 默认的「暂无数据」(它是一句关于现实的断言)
    await expect(
      canvas(page),
      '主管首页出现了 antd 默认的「暂无数据」',
    ).not.toContainText('暂无数据', { timeout: 20_000 })
  })

  test('⭐⭐ 主管首页 · 领域文案取不到 ⇒ 不许用本地兜底话术顶替', async ({ page }) => {
    await failApi(page, '/api/profile')
    await openApp(page)
    await gotoView(page, 'chief')

    const hero = canvas(page).getByTestId('chief-hero')
    await expect(hero, '主管首页的英雄卡没渲染出来 ⇒ 断言锚点漂移了').toBeVisible({ timeout: 30_000 })

    // ⭐ 身份仍然亮明 (兜底的是**角色名**, 不是领域话术)
    await expect(hero, '领域文案取不到时主管身份塌陷了').toContainText('主管', { timeout: 20_000 })

    // ⭐⭐⭐ 关键格: **不许**出现本地硬编码的能力宣称 ——
    //   profile 接口挂了的时候整条对话链路也不通,
    //   页面却仍在宣称主管能派单/咨询/综合作答 ⇒ 「界面不许许诺做不到的事」。
    //   (而且下面**能力条**已经列了同样三条 ⇒ 它本来就是第二份重复宣称。)
    await expect(
      hero,
      '领域文案取不到时 hero 仍在本地兜底能力宣称 ⇒ 违反 D6',
    ).not.toContainText('团队的主管', { timeout: 20_000 })
    await expect(
      hero,
      '领域文案取不到时 hero 仍在本地兜底能力宣称 ⇒ 违反 D6',
    ).not.toContainText('综合作答', { timeout: 20_000 })
  })

  // ============================================================
  // 批次 8-Z: 管理台 —— **独立的数据源不许绑成一个失败单元**
  // ============================================================

  test('⭐⭐⭐ 管理台 · 权限清单取不到 ⇒ 角色表**照常显示**, 矩阵只读并说明取不到', async ({ page }) => {
    // ⭐⭐⭐ 缺陷 (8-Z, 探针取证, 不是推演):
    //   RoleManager 以前是 `Promise.all([listRoles(), listPermissions()])`
    //   ⇒ 权限清单一挂, **角色清单虽然取到了却被整个丢弃**
    //   ⇒ 表里显示「取不到」+ 错误详情写着「权限清单端点 500」
    //   ⇒ ① 管理员以为系统里一个角色都没有 (后端永远有 admin/editor/viewer)
    //     ⇒ 还会去**重建**角色; ② 排查被引到 /admin/roles (其实它 200 了)。
    await failApi(page, '/api/admin/permissions')
    await openApp(page)
    await gotoView(page, 'admin')
    await page.getByRole('tab', { name: '角色权限' }).click()
    await expect(page.getByRole('tab', { name: '角色权限' })).toBeVisible({ timeout: 20_000 })

    // ⭐⭐⭐ 关键格 ①: 角色清单**取到了** ⇒ 内置角色必须照常显示
    //   ⚠️ 必须过滤 visible: antd Tabs 会把切走的页签留在 DOM 里 (只是隐藏),
    //     直接 getByText().first() 会撞上那个隐藏副本 ⇒ 报"元素存在却是 hidden"。
    for (const role of ['admin', 'editor', 'viewer']) {
      await expect(
        canvas(page).getByText(role, { exact: false }).filter({ visible: true }).first(),
        `权限清单一挂, 角色「${role}」就从表里消失了 ⇒ 可用的数据被丢弃了`,
      ).toBeVisible({ timeout: 30_000 })
    }

    // ⭐⭐⭐ 关键格 ②: 打开**创建角色**弹窗看矩阵 ——
    //   ⚠️⚠️ 为什么不看「编辑角色」弹窗: 系统角色的矩阵本来就 disabled
    //     (`editRole.is_system === true`) ⇒ 它的 `data-readonly` 恒为 'true'
    //     ⇒ 在那儿断言 = **空断言** (恒绿)。创建角色的矩阵没有这层 ⇒ 判据才有区分力。
    await page.getByRole('button', { name: '创建角色' }).click()
    const matrix = page.getByTestId('role-perm-matrix')
    await expect(matrix, '权限矩阵没渲染出来 ⇒ 断言锚点漂移了').toBeVisible({ timeout: 30_000 })

    // ⭐⭐⭐ 关键格 ③: 失败原因必须**指向它自己**
    const err = page.getByTestId('role-perm-matrix-error')
    await expect(err, '权限清单取不到, 矩阵却没说明 ⇒ 失败被藏起来了').toBeVisible({ timeout: 30_000 })
    await expect(err).toContainText('权限清单取不到')
    await expect(err, '失败原因指向了错的对象 ⇒ 排查被引错').not.toContainText('角色列表取不到')

    // ⭐⭐⭐ 关键格 ④: 矩阵必须**只读** (界面不许许诺做不到的事)
    await expect(
      matrix,
      '权限清单取不到, 矩阵却没标成只读 ⇒ 界面在许诺"还能改"',
    ).toHaveAttribute('data-readonly', 'true')
    await expect(
      matrix.locator('input[type="checkbox"]:not([disabled])'),
      '权限清单取不到, 矩阵里却还有可勾选的框 ⇒ 用户能勾一份根本不存在的清单',
    ).toHaveCount(0)
  })

  test('⭐⭐⭐ 管理台 · 角色清单取不到 ⇒ 用户表**照常显示**, 只局部说明「角色清单取不到」', async ({ page }) => {
    // ⭐⭐⭐ 缺陷 (8-Z): UserManager 以前是 `Promise.all([listUsers(), listRoles(), listTeams()])`
    //   ⇒ 角色清单一挂, **用户清单虽然取到了却被整个丢弃** ⇒ 管理员以为系统里一个用户都没有。
    await failApi(page, '/api/admin/roles')
    await openApp(page)
    await gotoView(page, 'admin')
    await expect(page.getByRole('tab', { name: '用户管理' })).toBeVisible({ timeout: 20_000 })

    // ⭐⭐⭐ 关键格 ①: 用户清单**取到了** ⇒ admin 那一行必须还在界面上
    //   (如果整张表被替换成失败提示, 这里就一个 cell 都找不到)
    const adminCell = canvas(page).getByRole('cell', { name: 'admin', exact: true }).first()
    await expect(
      adminCell,
      '角色清单一挂, 用户表里的 admin 就消失了 ⇒ 可用的数据被丢弃了',
    ).toBeVisible({ timeout: 30_000 })
    await expect(adminCell).toHaveText('admin')

    // ⭐⭐⭐ 关键格 ②: 失败原因必须**指向它自己** + **只局部**
    const partial = canvas(page).getByTestId('user-admin-partial-error')
    await expect(
      partial,
      '角色清单一挂, 界面却没说取不到 ⇒ 失败被藏起来了',
    ).toBeVisible({ timeout: 30_000 })
    await expect(partial).toContainText('角色清单取不到')
    await expect(
      partial,
      '局部说明说成了「用户列表取不到」⇒ 失败原因指向错的对象',
    ).not.toContainText('用户列表取不到')
  })

  test('⭐⭐ 管理台 · 权限清单取得到 ⇒ 矩阵**不是**只读 (正对照)', async ({ page }) => {
    // ⭐ 正对照必须有: 否则「把所有矩阵都标成只读」这种改动也能让上面那条全绿。
    await openApp(page)
    await gotoView(page, 'admin')
    await page.getByRole('tab', { name: '角色权限' }).click()
    await page.getByRole('button', { name: '创建角色' }).click()
    const matrix = page.getByTestId('role-perm-matrix')
    await expect(matrix, '权限矩阵没渲染出来 ⇒ 断言锚点漂移了').toBeVisible({ timeout: 30_000 })
    await expect(
      matrix,
      '权限清单取得到, 矩阵却被标成只读 ⇒ 界面在许诺做不到的事',
    ).toHaveAttribute('data-readonly', 'false')
  })

  // ============================================================
  // 批次 8-AA: 「待批 N」—— 「取不到」不许被渲染成「0」
  // ============================================================

  test('⭐⭐⭐ 审批端点取不到 ⇒ 通知 FAB 显示问号徽标(不是一枚消失的徽标)', async ({ page }) => {
    // ⭐⭐⭐ 缺陷 (8-AA, 探针取证):
    //   pendingApprovalCount 以前**只判口径、不判失败** ⇒ 审批端点 500 时,
    //   store 把 total 清零却仍记着 scope ⇒ 它返回 **0**
    //   ⇒ FAB 角标整枚消失 ⇒ 与「真的是 0」**完全一样**
    //   ⇒ 用户读成"没有待批" ⇒ 审批被**静默跳过**。
    await failApi(page, '/api/approvals')
    await openApp(page)
    // 进审批中心 ⇒ 该视图挂载时会真的拉一次审批端点 ⇒ 失败状态落到 store
    await gotoView(page, 'approvals')

    // ⭐⭐⭐ 关键格: 角标位置必须**有东西**, 而且是**问号**
    const fabBadge = page.getByTestId('message-dock-fab').getByTestId('unknown-count-badge')
    await expect(
      fabBadge,
      '审批端点取不到, FAB 角标却整枚消失 ⇒ 与「待批 0」不可区分 ⇒ 审批被静默跳过',
    ).toBeVisible({ timeout: 30_000 })
    await expect(fabBadge).toHaveText('?')
    // ⭐⭐ 而且不许显示数字 0 (那正是"算出来是 0"的读法)
    await expect(fabBadge, '取不到时显示成了数字 ⇒ 故障被读成了「没有待批」').not.toHaveText('0')
  })

  test('⭐⭐⭐ 审批端点取不到 ⇒ 审批中心页签也显示问号徽标', async ({ page }) => {
    await failApi(page, '/api/approvals')
    await openApp(page)
    await gotoView(page, 'approvals')

    // ⭐ 页签上的那枚 —— 同一个「待批数」, 同一个写法
    const tab = page.getByRole('tab', { name: /审批中心/ })
    await expect(tab, '审批中心页签没渲染出来 ⇒ 断言锚点漂移了').toBeVisible({ timeout: 30_000 })
    const tabBadge = tab.getByTestId('unknown-count-badge')
    await expect(
      tabBadge,
      '审批端点取不到, 审批中心页签上却没有问号 ⇒ 与「待批 0」不可区分',
    ).toBeVisible({ timeout: 30_000 })
    await expect(tabBadge).toHaveText('?')
  })

  test('⭐⭐ 审批端点取得到且真的没有 ⇒ 不显示问号 (正对照)', async ({ page }) => {
    // ⭐ 正对照必须有: 否则「把所有徽标都换成问号」的改动也能让上面两条全绿。
    await fulfillApi(page, '/api/approvals', { approvals: [], total: 0 })
    await openApp(page)
    await gotoView(page, 'approvals')

    // 前置: 审批端点确实返回了「空的待批集合」
    await expect(
      page.getByTestId('message-dock-fab'),
      '通知 FAB 没渲染出来 ⇒ 前置条件不成立',
    ).toBeVisible({ timeout: 30_000 })
    await expect(
      page.getByTestId('message-dock-fab').getByTestId('unknown-count-badge'),
      '真的没有待批却挂上了问号 ⇒ 「正常」被误读成「不知道」',
    ).toHaveCount(0)
    await expect(
      page.getByRole('tab', { name: /审批中心/ }).getByTestId('unknown-count-badge'),
      '真的没有待批, 审批中心页签上却挂上了问号 ⇒ 「正常」被误读成「不知道」',
    ).toHaveCount(0)
  })

  test('⭐⭐⭐ 名册取不到 ⇒ 通知抽屉说「取不到」, 不说「没有员工在推进任务」', async ({ page }) => {
    // ⭐⭐⭐ 同族第二处 (8-AA): 通知抽屉的「员工动态」区段以前**不认名册失败**
    //   ⇒ 名册接口一挂, 它说「名册轮询里没有员工在推进任务」
    //   ⇒ 把一次数据库故障演成了"公司今天很闲"。
    await failApi(page, '/api/employees')
    await openApp(page)

    // 点开通知抽屉 (左下角 FAB)
    const fab = page.getByTestId('message-dock-fab')
    await expect(fab, '通知 FAB 没渲染出来 ⇒ 前置条件不成立').toBeVisible({ timeout: 30_000 })
    await fab.click()

    const drawer = page.getByTestId('notification-drawer')
    await expect(drawer, '通知抽屉没打开 ⇒ 前置条件不成立').toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 关键格: 必须**说取不到**
    const rosterErr = drawer.getByTestId('notification-roster-load-error')
    await expect(
      rosterErr,
      '名册取不到, 抽屉里的「员工动态」却没有任何失败提示 ⇒ 失败被藏起来了',
    ).toBeVisible({ timeout: 30_000 })
    // ⭐⭐⭐ 关键格: 「没有员工在推进任务」是**假话** —— 真相是"没取到"
    await expect(
      drawer,
      '名册取不到时说了「没有员工在推进任务」⇒ 把故障演成了日常',
    ).not.toContainText('名册轮询里没有员工在推进任务', { timeout: 20_000 })
  })
})
