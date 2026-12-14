/**
 * nav.ts — 浏览器级测试的统一视图入口
 *
 * 为什么必须有这个文件 (2026-10-27 回归分诊结论):
 *   "导航改版 = 测试入口失明", 与产品代码同权重的第一现场。
 *
 * ⭐ 2026-12-15 布局调整后的入口表 (views.ts 是唯一真相源):
 *   · 「知识库」与「虚拟员工」是**并列的两个大模块**, 左栏顶部模块切换器
 *     (`module-switch-knowledge` / `module-switch-workforce`) 可随时切换。
 *   · 知识库模式左栏只有「会话（对话管理：新建/搜索/历史列表）」+ 底部「设置」
 *     (`rail-settings`); 默认主画布是知识问答(chat), 左栏**没有**
 *     「标准 RAG 知识库」这个导航项 —— 回对话靠会话列表/新建会话。
 *   · 知识库侧其余入口收进设置页 (分组折叠)。
 *   · 虚拟员工模块保留自己的左栏分组 (工位 / 编排 / 审批 / 观测)。
 *
 *   chat         → 模块[知识库] → 对话画布 (已在对话画布则不动; 否则点会话项/新建会话)
 *   docs         → 设置页 → 文档管理 (rail-document-manager)   ⇒ 右抽屉
 *   graph        → 设置页 → 知识图谱 (rail-graph)              ⇒ 70vw 右抽屉
 *   ontology     → 设置页 → 知识与检索 → 本体 (settings-entry-ontology)
 *   office       → 模块[虚拟员工] → 工位组 → 办公室场景 (rail-office)
 *   chief        → 模块[虚拟员工] → 工位组 → 主管 (rail-chief)
 *   employees    → 模块[虚拟员工] → 工位组 → 全部员工 (rail-employees)
 *   orchestration→ 模块[虚拟员工] → 编排 (rail-view-orchestration)
 *   approvals    → 模块[虚拟员工] → 审批 (rail-view-approvals)
 *   observability→ 模块[虚拟员工] → 观测 (rail-view-observability)
 *   tasks        → 编排页的「任务台」页签    (深链: 画布仍是编排页)
 *   dashboard    → 观测页的「运行大盘」页签  (深链: 画布仍是观测页)
 *   settings     → 左栏底部「设置」(rail-settings)
 *   extensions   → 设置页 → 系统 → 拓展 (settings-entry-extensions)
 *   admin        → 设置页 → 系统 → 管理 (settings-entry-admin)
 */
import type { Page } from '@playwright/test'

/** 模块切换按钮 (左栏顶部)。 */
const MODULE_SWITCH: Record<string, string> = {
  knowledge: 'module-switch-knowledge',
  workforce: 'module-switch-workforce',
}

/**
 * 窄屏断点 (px) —— 与产品侧 `src/hooks/useNarrowViewport.ts` 同值。
 *
 * ⭐ 2026-11-19 (批次 UX-v2 · F-1) 引入: 窄屏下左栏不再是常驻 260px,
 *   而是**覆盖层** (`position: fixed` + 默认 `visibility: hidden`),
 *   要先点顶栏的汉堡钮唤出。
 *   ⚠️ 改产品断点时**必须**同时改这里, 否则窄屏用例会集体变红。
 */
const NARROW_BREAKPOINT = 768

/**
 * ⭐ 窄屏下把左栏覆盖层唤出；宽屏、或覆盖层本来就是开的 ⇒ 什么都不做。
 *
 * 返回 true = "窄屏且已确保左栏可见"；false = "不是窄屏 / 没有汉堡钮"(调用方按原样报错)。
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
 *   Playwright 的 action 默认没有超时 —— 只有 expect 有。
 *   统一收口在这里: 先 waitFor(visible, **有超时**) → 再点。
 *   ⭐ 窄屏下左栏是覆盖层 ⇒ 左栏入口默认不可见 ⇒ 用**短探针**试一次,
 *   不中就唤出覆盖层再等满 timeout。
 */
async function clickWhenReady(page: Page, testId: string, timeout = 30_000): Promise<void> {
  const loc = page.getByTestId(testId)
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

/** 切到某个模块。模块切换不改变该模块**记住的画布**。 */
export async function gotoModule(page: Page, module: 'knowledge' | 'workforce'): Promise<void> {
  await clickWhenReady(page, MODULE_SWITCH[module])
  await page.getByTestId('module-rail').waitFor({ state: 'visible' })
}

/** 打开设置页 (知识库侧其余入口所在)。先确保在知识库模块, 再点底部设置。 */
export async function openSettings(page: Page): Promise<void> {
  await gotoModule(page, 'knowledge')
  await clickWhenReady(page, 'rail-settings')
  await page.getByTestId('settings-page').waitFor({ state: 'visible', timeout: 30_000 })
}

/**
 * 回到知识库默认主画布（知识问答）。
 *
 * ⭐ 2026-12-15: 左栏不再有 rail-view-chat 静态条目 —— 对话画布通过
 *   「会话」分组进入：已在对话画布(输入框可见)则不动；否则点第一条会话
 *   （没有会话就点「新建会话」）⇒ onOpened 切回 chat 画布。
 */
export async function gotoChat(page: Page): Promise<void> {
  await gotoModule(page, 'knowledge')
  const input = page.getByPlaceholder('输入您的问题...')
  if (await input.isVisible().catch(() => false)) return

  const vp = page.viewportSize()
  if (vp && vp.width <= NARROW_BREAKPOINT) await ensureRailOpen(page)

  const firstConv = page.locator('.module-rail .ant-conversations-item').first()
  if (await firstConv.count()) {
    await firstConv.waitFor({ state: 'visible', timeout: 30_000 })
    await firstConv.click()
  } else {
    const createBtn = page.locator('.module-rail').getByRole('button', { name: /新建会话/ })
    await createBtn.waitFor({ state: 'visible', timeout: 30_000 })
    await createBtn.click()
  }
  await input.waitFor({ state: 'visible', timeout: 30_000 })
}

export async function gotoView(page: Page, view: string): Promise<void> {
  switch (view) {
    // ---------- 知识库模块 ----------
    case 'chat':
      await gotoChat(page)
      return
    case 'settings':
      await openSettings(page)
      return
    case 'docs':
      await openSettings(page)
      await clickWhenReady(page, 'rail-document-manager')
      return
    case 'graph':
      await openSettings(page)
      await clickWhenReady(page, 'rail-graph')
      return
    case 'ontology':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-ontology')
      return

    // ---------- 虚拟员工模块 ----------
    case 'office':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-office')
      return
    case 'chief':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-chief')
      return
    case 'employees':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-employees')
      return
    case 'orchestration':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-view-orchestration')
      return
    case 'approvals':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-view-approvals')
      return
    case 'observability':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-view-observability')
      return

    // ---------- 深链: 画布不变, 只切页签 ----------
    case 'tasks':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-view-orchestration')
      await page.getByText('任务台', { exact: true }).waitFor({ state: 'visible', timeout: 30_000 })
      await page.getByText('任务台', { exact: true }).click()
      return
    case 'dashboard':
      await gotoModule(page, 'workforce')
      await clickWhenReady(page, 'rail-view-observability')
      await page.getByText('运行大盘', { exact: true }).waitFor({ state: 'visible', timeout: 30_000 })
      await page.getByText('运行大盘', { exact: true }).click()
      return

    // ---------- 系统入口 (设置页「系统」组) ----------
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
 * 左栏工位组点员工进工作台 (员工位由名册数据渲染)。
 *
 * ⚠️⚠️ 这里**不负责导航** —— 调用方必须先把页面落到应用里 (`page.goto('/')`)。
 */
export async function gotoEmployeeWorkspace(page: Page, employeeId: string): Promise<void> {
  await gotoModule(page, 'workforce')
  await clickWhenReady(page, `rail-employee-${employeeId}`)
}
