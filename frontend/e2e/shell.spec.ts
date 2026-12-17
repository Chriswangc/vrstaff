/**
 * ============================================================
 * shell.spec.ts — 单模块工业运维工作台 · 外壳与跨视图烟测（浏览器级）
 * ============================================================
 *
 * ★ 2026-12-16 S5：双模块 IA（知识库 / 虚拟员工）整体退役，收敛为**一个模块**
 *   「运维工作台」—— 左栏分组渲染自 `src/views.ts`（唯一导航真相源）。
 *   旧 shell.spec 守的双模块切换器 / rail-office / rail-employees / chief /
 *   workspace / office 等入口**全部随模块删除**，这份用例改写为守新 IA：
 *
 *   1. 左栏六组（会话 / 运行 / 资产 / 知识 / 语义 / 系统）+ 底部设置
 *      ⇒ 静态条目 `rail-view-<view>` 全部按 `views.ts` 声明渲染；
 *      ⇒ 双模块切换器 (`module-switch-*`) **不存在**（不许复活）。
 *   2. 每个画布视图从**真实入口**点进去，断言标志性元素渲染出来，
 *      全程无未捕获异常、无失败请求。
 *
 * ⚠️ console 错误不当失败（antd deprecation / favicon 404 等噪声），
 *    只拦确定是缺陷的两类：未捕获异常 (`pageerror`) 与失败请求 (>=400)。
 * ⚠️ 抽屉型视图（docs / graph）单独在 documents / graph 用例里验：
 *    隔离后端没有 Neo4j ⇒ 图谱请求会降级，不能算"页面缺陷"。
 */

import { test, expect, type Page, type ConsoleMessage } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView, railGroup, type NavView } from './nav'

/** 已登录上下文（globalSetup 已备好 storageState）。 */
test.use({ storageState: AUTH_STATE_PATH })

interface PageFaults {
  pageErrors: string[]
  consoleErrors: string[]
  badResponses: string[]
}

function watchFaults(page: Page): PageFaults {
  const faults: PageFaults = { pageErrors: [], consoleErrors: [], badResponses: [] }
  page.on('pageerror', (err) => faults.pageErrors.push(String(err)))
  page.on('console', (msg: ConsoleMessage) => {
    if (msg.type() === 'error') faults.consoleErrors.push(msg.text())
  })
  page.on('response', (res) => {
    if (res.status() >= 400 && !res.url().includes('favicon')) {
      faults.badResponses.push(`${res.status()} ${res.url()}`)
    }
  })
  return faults
}

function faultReport(faults: PageFaults): string {
  return [
    faults.pageErrors.length ? `未捕获异常:\n  - ${faults.pageErrors.join('\n  - ')}` : '',
    faults.consoleErrors.length ? `控制台错误:\n  - ${faults.consoleErrors.join('\n  - ')}` : '',
    faults.badResponses.length ? `失败请求:\n  - ${faults.badResponses.join('\n  - ')}` : '',
  ]
    .filter(Boolean)
    .join('\n')
}

/** 左栏静态条目（`rail-view-<view>`）—— 与 views.ts 的六组声明一致。 */
const RAIL_VIEWS = [
  'chat',
  'tasks',
  'approvals',
  'devices',
  'ontology',
  'alignments',
  'mechanism',
  'draft-import',
  'observability',
] as const

/** 左栏分组（`rail-group-<title>`）。 */
const RAIL_GROUPS = ['会话', '运行', '资产', '知识', '语义', '系统'] as const

test.describe('工业运维工作台 · 外壳', () => {
  test('左栏六组 + 九个画布条目 + 底部设置；双模块切换器已退役', async ({ page }) => {
    await page.goto('/')
    // 默认画布 = 对话（登录后首屏）
    await expect(page.getByPlaceholder('输入您的问题...').first()).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('module-rail')).toBeVisible()

    for (const title of RAIL_GROUPS) {
      await expect(railGroup(page, title), `左栏分组「${title}」不见了`).toBeVisible()
    }
    for (const v of RAIL_VIEWS) {
      await expect(page.getByTestId(`rail-view-${v}`), `左栏条目 ${v} 不见了`).toBeVisible()
    }
    await expect(page.getByTestId('rail-settings')).toBeVisible()

    // ⛔ 已退役的双模块切换器：不许复活
    await expect(page.getByTestId('module-switch-knowledge')).toHaveCount(0)
    await expect(page.getByTestId('module-switch-workforce')).toHaveCount(0)
    // ⛔ 已删视图的旧入口
    for (const dead of ['rail-office', 'rail-chief', 'rail-employees', 'rail-view-orchestration', 'rail-view-workforce']) {
      await expect(page.getByTestId(dead)).toHaveCount(0)
    }
  })

  test('逐页打开全部画布视图，无未捕获异常 / 失败请求', async ({ page }) => {
    const faults = watchFaults(page)
    await page.goto('/')
    await expect(page.getByPlaceholder('输入您的问题...').first()).toBeVisible({ timeout: 20_000 })

    const views: { view: NavView; landmark: () => ReturnType<Page['locator']> }[] = [
      { view: 'tasks', landmark: () => page.getByTestId('orch-description') },
      { view: 'approvals', landmark: () => page.getByRole('tab', { name: /任务台|审批中心/ }).first() },
      { view: 'devices', landmark: () => page.getByRole('heading', { name: '设备台账' }) },
      { view: 'ontology', landmark: () => page.getByRole('heading', { name: '本体契约 · 对象与约束' }) },
      { view: 'alignments', landmark: () => page.getByRole('heading', { name: '对齐复核' }) },
      { view: 'mechanism', landmark: () => page.getByRole('heading', { name: '机理规则' }) },
      { view: 'draft-import', landmark: () => page.getByRole('heading', { name: 'AO 离线初稿导入' }) },
      { view: 'observability', landmark: () => page.getByTestId('trace-summary') },
      { view: 'settings', landmark: () => page.getByTestId('settings-page') },
      { view: 'extensions', landmark: () => page.getByTestId('settings-entry-extensions').or(page.locator('.ant-table, .ant-empty').first()) },
      { view: 'admin', landmark: () => page.getByRole('tab', { name: '用户管理' }) },
      { view: 'chat', landmark: () => page.getByPlaceholder('输入您的问题...').first() },
    ]

    for (const { view, landmark } of views) {
      await gotoView(page, view)
      await expect(landmark(), `视图 ${view} 的标志性元素没渲染出来`).toBeVisible({ timeout: 30_000 })
    }

    const report = faultReport(faults)
    expect(report, `跨视图浏览期间出现页面故障:\n${report}`).toBe('')
  })
})
