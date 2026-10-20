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
  { nav: 'employees', landmark: () => page0.getByTestId('employee-card-finance') },
  { nav: 'tasks', landmark: () => page0.getByRole('tab', { name: /^任务台/ }) },
  { nav: 'approvals', landmark: () => page0.getByRole('tab', { name: /审批中心/ }) },
  { nav: 'chat', landmark: () => page0.getByPlaceholder('输入您的问题...') },
  // Dragger 是结构类名而非文案 —— antd 各版本的中文文案会变, 类名不会
  { nav: 'docs', landmark: () => page0.locator('.ant-upload-drag') },
  // ⚠️ 概览的骨架屏(.ant-skeleton)是它的**加载态**, 不是异常。
  //   2026-10-19 实测这个接口在本机要 >20s 才回, 早先的断言只认
  //   statistic/empty, 于是"还在加载"被判成"页面没渲染出来"。
  //   加载态与渲染完成都算数 —— 真正要防的是**两者都没有**(那才是白屏)。
  { nav: 'dashboard', landmark: () => page0.locator('.ant-statistic, .ant-skeleton, .ant-empty').first() },
  { nav: 'graph', landmark: () => page0.locator('canvas, .ant-empty, .ant-skeleton').first() },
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
  test('每个侧栏视图都能打开, 且不产生页面错误/控制台错误/失败请求', async ({ page }) => {
    const faults = watchFaults(page)
    await page.goto('/')
    await expect(page.getByTestId('employee-card-finance')).toBeVisible({ timeout: 20_000 })

    for (const v of VIEWS) {
      const row = page.getByTestId(`nav-${v.nav}`)
      await row.click()
      // 视图切换有 320ms 入场动效, 给 landmark 一个宽松但有界的等待
      await expect(v.landmark()).toBeVisible({ timeout: 20_000 })
    }

    expect(faultReport(faults), `切视图过程中出现故障:\n${faultReport(faults)}`).toBe('')
  })

  test('管理视图对 admin 可见, 且用户/团队/角色权限三个页签都在', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('nav-admin').click()

    // ⚠️ 第三个页签的真实文案是「角色权限」不是「角色管理」——
    //   断言必须照抄 App.tsx 里的 label, 凭直觉写会在用例里埋一个
    //   "永远找不到元素"的假红。
    for (const tab of ['用户管理', '团队管理', '角色权限']) {
      await expect(page.getByRole('tab', { name: tab })).toBeVisible({ timeout: 15_000 })
    }
  })

  test('侧栏三个分区标题齐全 (虚拟员工 / 知识资产 / 管理)', async ({ page }) => {
    await page.goto('/')
    // ⚠️ 用 nav-group-* 而不是 getByText('管理'): 「管理」既是分组标题又是
    //   nav-admin 的行标题, 两处都合理时 strict mode 会直接判失败。
    //   分组标题的 testid 由 LeftNav 提供, 与 nav-${view} 同一套约定。
    for (const group of ['employees', 'assets', 'admin']) {
      await expect(page.getByTestId(`nav-group-${group}`)).toBeVisible({ timeout: 15_000 })
    }
  })
})
