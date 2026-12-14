/**
 * nav.ts — 浏览器级测试的统一视图入口
 *
 * 为什么必须有这个文件 (2026-10-27 回归分诊结论):
 *   2026-10-26 品牌重塑把导航从旧 LeftNav 换成了 TopNav(六大一级页) +
 *   次级下拉(拓展/管理) + StationRail(工位栏), 程序化视图(office/tasks/
 *   dashboard/graph)改为页内入口。9 个 spec 里 35 条用例还在点
 *   `nav-<view>` 旧 testid → 全部 60s 超时红, 而产品本身没有回归。
 *   "导航改版 = 测试入口失明", 与产品代码同权重的第一现场。
 *
 * ⭐⭐ 2026-12-15 知识库模式布局收敛:
 *   左栏**只剩两个入口** ——
 *     · 「标准 RAG 知识库」(rail-view-chat)  = 唯一一级页面
 *     · 「设置」(rail-settings)             = 其余全部功能入口的分组折叠页
 *   原来的模块切换器 / 会话组 / 文档组 / 工位组 / 底部多项设置区**全部退场**。
 *   会话列表、文档列表与知识图谱、本体、检索配置、虚拟员工全部页面
 *   (办公室/主管/员工工位/全部员工/编排/审批/观测)、拓展、管理都从
 *   设置页 (`SettingsPage`) 进入 —— 左栏的「设置」入口在这些视图下保持选中。
 *   ⇒ 下面的映射表**就是**新 IA 的入口表, 改版时只改这一个文件。
 *
 * 入口映射 (views.ts 是唯一真相源):
 *   chat         → 左栏「标准 RAG 知识库」(rail-view-chat)
 *   settings     → 左栏底部「设置」(rail-settings)
 *   docs         → 设置页 → 文档与知识图谱组 → 文档管理   ⇒ 右抽屉
 *   graph        → 设置页 → 文档与知识图谱组 → 知识图谱   ⇒ 70vw 右抽屉
 *   ontology     → 设置页 → 知识与检索组 → 本体
 *   office       → 设置页 → 虚拟员工组 → 办公室场景
 *   chief        → 设置页 → 虚拟员工组 → 主管
 *   employees    → 设置页 → 虚拟员工组 → 全部员工
 *   orchestration→ 设置页 → 虚拟员工组 → 编排
 *   approvals    → 设置页 → 虚拟员工组 → 审批
 *   observability→ 设置页 → 虚拟员工组 → 观测
 *   tasks        → 编排页的「任务台」页签    (深链: 画布仍是编排页)
 *   dashboard    → 观测页的「运行大盘」页签  (深链: 画布仍是观测页)
 *   extensions   → 设置页 → 系统组 → 拓展
 *   admin        → 设置页 → 系统组 → 管理 (admin 角色)
 *   员工工作台   → 设置页 → 虚拟员工组 → 工位/员工位
 */
import type { Page } from '@playwright/test'

/**
 * 窄屏断点 (px) —— 与产品侧 `src/hooks/useNarrowViewport.ts` 同值。
 *
 * ⭐ 2026-11-19 (批次 UX-v2 · F-1) 引入: 窄屏下左栏不再是常驻 260px,
 *   而是**覆盖层** (`position: fixed` + 默认 `visibility: hidden`),
 *   要先点顶栏的汉堡钮唤出。
 *   ⇒ 左栏里的入口 (rail-*) 在窄屏下**默认不可见** ⇒ 浏览器级用例直接点会超时。
 *   ⚠️ 这个断点与产品侧是**两处真相**(产品侧那个在 React hook 里):
 *   改产品断点时**必须**同时改这里, 否则窄屏用例会集体变红。
 */
const NARROW_BREAKPOINT = 768

/**
 * ⭐ 窄屏下把左栏覆盖层唤出；宽屏、或覆盖层本来就是开的 ⇒ 什么都不做。
 *
 * 返回 true = "窄屏且已确保左栏可见"；false = "不是窄屏 / 没有汉堡钮"(调用方按原样报错)。
 *
 * 为什么必须这样做 (2026-11-19 实测):
 *   UX-v2 之后窄屏(≤768px)的左栏是 `position: fixed` + `visibility: hidden`
 *   的覆盖层 ⇒ `rail-settings` 这类条目**在 DOM 里但不可见**
 *   ⇒ Playwright 的 `waitFor({state:'visible'})` 一路等到超时,
 *   症状是"这条用例很慢", 真因是"入口被覆盖层收起来了"。
 */
async function ensureRailOpen(page: Page): Promise<boolean> {
  const vp = page.viewportSize()
  if (!vp || vp.width > NARROW_BREAKPOINT) return false

  const btn = page.getByTestId('topnav-menu')
  if (!(await btn.isVisible().catch(() => false))) return false

  const rail = page.getByTestId('module-rail')
  if (await rail.isVisible().catch(() => false)) return true

  await btn.click()
  await rail.waitFor({ state: 'visible', timeout: 10_000 })
  return true
}

/**
 * ⭐⭐ 等元素出现再点 (2026-10-29 浏览器级回归修正)。
 *
 *   为什么必须有这一步: **Playwright 的 action 默认没有超时** —— 只有 expect 有。
 *   于是"元素还不存在"不会快速报错, 而是 click 一路等到**整条用例**超时
 *   (实测 2 分钟), 症状是"这条用例很慢", 真因却是"我没等它出现"。
 *   ⇒ 更糟的是它把**真因**盖住了: 失败信息只说 "click 超时",
 *   看不出"那个入口根本没渲染出来"(是没登录? 是没导航? 是模块切错了?)。
 *
 *   统一收口在这里: 先 waitFor(visible, **有超时**) → 再点。
 *   于是失败信息直指"哪个入口没出现", 而不是一句没头没脑的 click 超时。
 *
 *   ⭐ 2026-11-19 (批次 UX-v2 · F-1) 追加: 窄屏下左栏是覆盖层 ⇒ 左栏入口默认不可见。
 *   ⇒ 元素**不可见**且处于窄屏时, 先唤出覆盖层再等一次。
 *   ⚠️ 宽屏路径与"元素真的不存在"的报错**逐字不变** —— 只在窄屏才走这条支路。
 *   ⭐ 2026-12-15: 设置页内部的入口在**画布**里 (不是左栏覆盖层), 窄屏下默认就是可见的
 *   ⇒ 这里先短探针检查可见性, 可见就直接点 (不会误开左栏覆盖层)。
 */
async function clickWhenReady(page: Page, testId: string, timeout = 30_000): Promise<void> {
  const loc = page.getByTestId(testId)
  // ⭐ 窄屏下左栏是覆盖层 ⇒ 入口默认不可见 ⇒ 先用**短探针**试一次,
  //   不中就唤出覆盖层再等满 timeout (否则每次窄屏点击都要白等 30s)。
  const vp = page.viewportSize()
  const narrow = !!vp && vp.width <= NARROW_BREAKPOINT
  try {
    await loc.waitFor({ state: 'visible', timeout: narrow ? 2_000 : timeout })
  } catch (err) {
    if (!(await ensureRailOpen(page))) throw err
    await loc.waitFor({ state: 'visible', timeout })
  }
  await loc.click()
}

/**
 * 打开设置页 (左栏底部唯一设置入口)。
 *
 * 会话/文档/图谱/本体/检索配置/虚拟员工全部/拓展/管理都在设置页里 ——
 * 进入任何这类视图之前先走这里。
 */
export async function openSettings(page: Page): Promise<void> {
  await clickWhenReady(page, 'rail-settings')
  await page.getByTestId('settings-page').waitFor({ state: 'visible', timeout: 30_000 })
}

export async function gotoView(page: Page, view: string): Promise<void> {
  switch (view) {
    // ---------- 左栏两个一级入口 ----------
    case 'chat':
      await clickWhenReady(page, 'rail-view-chat')
      return
    case 'settings':
      await openSettings(page)
      return

    // ---------- 设置页 · 文档与知识图谱 ----------
    case 'docs':
      await openSettings(page)
      await clickWhenReady(page, 'rail-document-manager')
      return
    case 'graph':
      await openSettings(page)
      await clickWhenReady(page, 'rail-graph')
      return

    // ---------- 设置页 · 知识与检索 ----------
    case 'ontology':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-ontology')
      return

    // ---------- 设置页 · 虚拟员工 ----------
    case 'office':
      await openSettings(page)
      await clickWhenReady(page, 'rail-office')
      return
    case 'chief':
      await openSettings(page)
      await clickWhenReady(page, 'rail-chief')
      return
    case 'employees':
      await openSettings(page)
      await clickWhenReady(page, 'rail-employees')
      return
    case 'orchestration':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-orchestration')
      return
    case 'approvals':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-approvals')
      return
    case 'observability':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-observability')
      return

    // ---------- 深链: 画布不变, 只切页签 ----------
    case 'tasks':
      await gotoView(page, 'orchestration')
      await page.getByText('任务台', { exact: true }).waitFor({ state: 'visible', timeout: 30_000 })
      await page.getByText('任务台', { exact: true }).click()
      return
    case 'dashboard':
      await gotoView(page, 'observability')
      await page.getByText('运行大盘', { exact: true }).waitFor({ state: 'visible', timeout: 30_000 })
      await page.getByText('运行大盘', { exact: true }).click()
      return

    // ---------- 设置页 · 系统 ----------
    case 'extensions':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-extensions')
      return
    case 'admin':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-admin')
      return

    default:
      throw new Error(`gotoView: 未知视图 ${view} (员工工作台请用 gotoEmployeeWorkspace)`)
  }
}

/**
 * 设置页工位组点员工进工作台 (员工位由名册数据渲染)。
 *
 * ⚠️⚠️ 这里**不负责导航** —— 调用方必须先把页面落到应用里 (`page.goto('/')`)。
 *   原因: 默认 page fixture 的起点是 `about:blank`, 左栏根本不存在。
 *   旧写法直接点入口 ⇒ click 一路等到用例超时(实测 2 分钟),
 *   症状是"这条用例很慢", 真因却是"我在一个还没打开的页面上找入口"。
 */
export async function gotoEmployeeWorkspace(page: Page, employeeId: string): Promise<void> {
  await openSettings(page)
  await clickWhenReady(page, `rail-employee-${employeeId}`)
}
