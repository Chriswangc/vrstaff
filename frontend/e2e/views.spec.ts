/**
 * ============================================================
 * views.spec.ts — 跨视图烟测（浏览器级）
 * ============================================================
 *
 * 为什么先写这一份，而不是直接按模块深挖:
 *   这是**唯一一个能一次性覆盖 9 个视图**的用例形态。每个视图点一次、
 *   断言它自己的标志性元素 + 全程不产生控制台/页面错误。
 *   成本极低，信号极高: React key 警告、fetch 500、antd 受控组件报错、
 *   G6 canvas 在无头浏览器里炸掉 —— 这些**只有真浏览器看得见**，而 vitest
 *   与 backend/tests_e2e 全都看不见（前者不渲染，后者不过浏览器）。
 *
 * ⚠️ console 错误为什么必须当失败处理:
 *   "页面看起来正常"不等于"没有错误"。antd 的受控/非受控切换、React 的
 *   key 重复、fetch 的 4xx/5xx 都会先在控制台留痕再被 UI 吞掉。把它们
 *   升成断言，等于把"肉眼没发现"变成"跑一次就知道"。
 *
 * ⚠️ 但**不能**把所有 console.error 都算失败:
 *   浏览器对 favicon 404、对 antd 的 deprecation 提示、对 React DevTools
 *   的提示都会写 console.error。这里只拦**确定是缺陷**的两类 —— 未捕获
 *   异常(pageerror)与失败的网络请求(response >= 400)。噪声不进断言,
 *   否则这条用例会变成"哪天都必须改的 flaky 源"。
 */

import { test, expect, type Page, type ConsoleMessage } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule, gotoView, openSettings } from './nav'

/** 已登录上下文 (globalSetup 已备好 storageState)。 */
test.use({ storageState: AUTH_STATE_PATH })

interface PageFaults {
  pageErrors: string[]
  consoleErrors: string[]
  badResponses: string[]
}

/**
 * 挂上三类"看不见的缺陷"采集器。
 * ⚠️ 必须在 goto 之前挂 —— 否则首屏渲染期的错误会漏掉。
 */
function watchFaults(page: Page): PageFaults {
  const faults: PageFaults = { pageErrors: [], consoleErrors: [], badResponses: [] }
  page.on('pageerror', (err) => faults.pageErrors.push(String(err)))
  page.on('console', (msg: ConsoleMessage) => {
    if (msg.type() === 'error') faults.consoleErrors.push(msg.text())
  })
  page.on('response', (res) => {
    // ⚠️ 排除 favicon: 浏览器一定会去要它, vite dev 下 404 是常态而非缺陷。
    //   把它算成"失败请求"会让这条用例永久红, 而红的原因与产品无关。
    if (res.status() >= 400 && !res.url().includes('favicon')) {
      faults.badResponses.push(`${res.status()} ${res.url()}`)
    }
  })
  return faults
}

/** 把采集到的故障渲染成一条能直接读的失败信息。 */
function faultReport(faults: PageFaults): string {
  return [
    faults.pageErrors.length ? `未捕获异常:\n  - ${faults.pageErrors.join('\n  - ')}` : '',
    faults.consoleErrors.length ? `控制台错误:\n  - ${faults.consoleErrors.join('\n  - ')}` : '',
    faults.badResponses.length ? `失败请求:\n  - ${faults.badResponses.join('\n  - ')}` : '',
  ]
    .filter(Boolean)
    .join('\n')
}

/**
 * 每个视图点一次, 断言它自己的标志性元素真的渲染出来了。
 *
 * ⚠️ 选择器必须**唯一**: `getByRole('textbox')` 在对话视图里同时命中
 *   侧栏的"搜索历史会话"输入框和对话框的输入框, strict mode 直接报错;
 *   `getByText('虚拟员工')` 同时命中侧栏分组标题和名册的 <h1>。
 *   这类"两处都合理"的元素说明选择器写得太宽 —— 加限定条件,
 *   不要用 .first() 糊过去, 那是把"选错元素"变成"偶尔通过"。
 */
const VIEWS: { nav: string; landmark: () => ReturnType<Page['locator']> }[] = [
  { nav: 'employees', landmark: () => page0.getByTestId('employee-card-hr_assistant') },
  // 编排页: 「ActionBus 审计流水」页签是它的标志性元素
  // (⭐ 2026-12-05 切片 1: DAG 画布已删除, 画布默认落在审计流水页签)
  { nav: 'orchestration', landmark: () => page0.getByTestId('orch-description') },
  { nav: 'approvals', landmark: () => page0.getByRole('tab', { name: /审批中心/ }) },
  { nav: 'chat', landmark: () => page0.getByPlaceholder('输入您的问题...') },
  // Dragger 是结构类名而非文案 —— antd 各版本的中文文案会变, 类名不会
  // (文档现在是**右抽屉**里的总表, 不再是一个独立页面)
  { nav: 'docs', landmark: () => page0.locator('.ant-upload-drag') },
  { nav: 'observability', landmark: () => page0.getByTestId('trace-summary') },
  // ⚠️ 概览大盘是观测页的页签, 骨架屏是**加载态**不是异常: statistic/empty/
  //   skeleton 都算"渲染出来了", 真正要防的是三者皆无 (白屏)。
  { nav: 'dashboard', landmark: () => page0.locator('.ant-statistic, .ant-skeleton, .ant-empty').first() },
  // 任务台是编排页的第三个页签
  { nav: 'tasks', landmark: () => page0.getByRole('tab', { name: /^任务台/ }) },
  // 图谱是**70vw 右抽屉**(左栏文档组末项进入), 不再是独立页面
  { nav: 'graph', landmark: () => page0.locator('canvas, .ant-empty, .ant-skeleton').first() },
  // 办公室场景是虚拟员工模块的默认画布
  { nav: 'office', landmark: () => page0.getByRole('button', { name: /HR 助理 · / }) },
  // 设置区在左栏底部 (两模块共享)
  { nav: 'extensions', landmark: () => page0.locator('.ant-table, .ant-empty').first() },
  { nav: 'admin', landmark: () => page0.getByRole('tab', { name: '用户管理' }) },
]

/**
 * ⚠️ `page0` 是模块级的占位: VIEWS 在模块加载期求值, 那时还没有 page。
 *   每个 landmark 都是**惰性闭包**, 真正取元素发生在用例体内 —— 这是
 *   为了让 9 个视图共用一张表而不必把 page 传进每个闭包。
 */
let page0: Page

test.beforeEach(async ({ page }) => {
  page0 = page
})

test.describe('跨视图烟测', () => {
  test('每个视图都能从真实入口打开, 且不产生页面错误/控制台错误/失败请求', async ({ page }) => {
    const faults = watchFaults(page)
    await page.goto('/')
    // ⭐ 2026-10-29 双模块 IA: 首屏是**知识库对话**(默认模块), 不是名册。
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })

    for (const v of VIEWS) {
      // ⭐ 导航入口统一收在 nav.ts (左栏模块切换 + 分组条目 + 页内页签),
      //   改版时只改这一个文件。
      await gotoView(page, v.nav)
      // 视图切换有 320ms 入场动效, 给 landmark 一个宽松但有界的等待
      await expect(v.landmark()).toBeVisible({ timeout: 20_000 })
    }

    expect(faultReport(faults), `切视图过程中出现故障:\n${faultReport(faults)}`).toBe('')
  })

  test('管理视图对 admin 可见, 且用户/团队/角色权限三个页签都在', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'admin')

    // ⚠️ 第三个页签的真实文案是「角色权限」不是「角色管理」——
    //   断言必须照抄页面里的 label, 凭直觉写会在用例里埋一个
    //   "永远找不到元素"的假红。
    for (const tab of ['用户管理', '团队管理', '角色权限']) {
      await expect(page.getByRole('tab', { name: tab })).toBeVisible({ timeout: 15_000 })
    }
  })

  test('⭐ 知识库模式导航面: 左栏只有对话管理(会话分组) + 设置; 无「标准 RAG 知识库」标签; 知识库侧其余入口在设置页; 虚拟员工是并列模块可切换', async ({ page }) => {
    await page.goto('/')
    // 默认主画布仍是知识问答（输入框可见）
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 15_000 })
    // 顶部模块切换器: 知识库 / 虚拟员工并列, 可切换
    await expect(page.getByTestId('module-switch-knowledge')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByTestId('module-switch-workforce')).toBeVisible()
    // 知识库左栏: 会话（对话管理） + 底部设置
    await expect(page.getByTestId('rail-group-会话')).toBeVisible()
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible()
    await expect(page.getByTestId('rail-settings')).toBeVisible()
    await expect(page.getByTestId('rail-view-chat')).toHaveCount(0)
    await expect(page.locator('.module-rail')).not.toContainText('标准 RAG 知识库')
    await expect(page.getByTestId('rail-group-文档')).toHaveCount(0)

    // 进入设置页: 3 个知识库侧分组 + 原各入口都在 (会话只在左栏, 设置页不重复)
    await openSettings(page)
    for (const id of ['documents', 'knowledge', 'system']) {
      await expect(page.getByTestId(`settings-group-${id}`)).toBeVisible()
    }
    await expect(page.getByTestId('settings-group-conversations')).toHaveCount(0)
    await expect(page.getByTestId('settings-group-workforce')).toHaveCount(0)
    await expect(page.locator('[data-testid="settings-page"] [data-testid="sidebar-embedded"]')).toHaveCount(0)
    // 文档与图谱
    await expect(page.getByTestId('rail-document-manager')).toBeVisible()
    await expect(page.getByTestId('rail-graph')).toBeVisible()
    // 知识与检索
    await expect(page.getByTestId('settings-entry-ontology')).toBeVisible()
    await expect(page.getByTestId('settings-entry-drawer-retrieval-config')).toBeVisible()
    // 虚拟员工入口不在设置页里 (它是并列模块)
    for (const id of [
      'rail-office',
      'rail-chief',
      'rail-employees',
      'settings-entry-orchestration',
      'settings-entry-approvals',
      'settings-entry-observability',
    ]) {
      await expect(page.getByTestId(id), `${id} 不该出现在设置页`).toHaveCount(0)
    }
    // 系统
    await expect(page.getByTestId('settings-entry-extensions')).toBeVisible()
    await expect(page.getByTestId('settings-entry-admin')).toBeVisible()

    // 切到虚拟员工模块: 自己的导航分组都在, 知识库入口不出现
    await gotoModule(page, 'workforce')
    await expect(page.getByTestId('rail-group-工位')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByTestId('rail-office')).toBeVisible()
    await expect(page.getByTestId('rail-chief')).toBeVisible()
    await expect(page.getByTestId('rail-employees')).toBeVisible()
    await expect(page.getByTestId('rail-view-orchestration')).toBeVisible()
    await expect(page.getByTestId('rail-view-approvals')).toBeVisible()
    await expect(page.getByTestId('rail-view-observability')).toBeVisible()
    await expect(page.getByTestId('rail-group-会话')).toHaveCount(0)
    await expect(page.getByTestId('sidebar-embedded')).toHaveCount(0)
  })
})
