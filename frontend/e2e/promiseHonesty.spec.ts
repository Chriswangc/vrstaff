/**
 * ============================================================
 * promiseHonesty.spec.ts — 界面不许许诺做不到的事（浏览器级）
 * ============================================================
 *
 * 缺陷背景 (2026-10-30 批次 8-P):
 *
 *   ① ⭐⭐⭐ 文档管理器的「文件夹权限分组」下拉**选了不起作用**
 *      (表格的 dataSource 根本不按 permGroup 过滤), 而三个份数
 *      (78 / 24 / 19) 是**写死的** —— 后端既没有分组, 也没有"份数"。
 *      ⇒ 用户以为自己在缩小范围, 于是**漏看文档**。
 *
 *   ② ⭐⭐⭐ 「完成 / 失败」统计的窗口写死三处, **两个渲染点**各写一份
 *      (名册卡 / 办公室抽屉) ⇒ 改后端窗口只改得到一半, 界面上会继续
 *      挂着旧窗口而那个数其实是另一个窗口的。
 *
 *   ③ ⭐⭐ 通知 FAB 与通知抽屉在同一帧各调一次 loadApprovals()
 *      ⇒ 开一次抽屉打**两次** GET /api/approvals。
 *
 *   ④ ⭐⭐ 观测面板的快照写着**会腐化的实测数** ⇒ 拿过期成绩当现状。
 *
 * ⭐⭐ 为什么"窗口"这一条必须用**路由拦截**而不是"等后端返回":
 *   后端的窗口常量现在是 7, 而前端此前写死的也正好是 7 ⇒
 *   "界面显示的 == 后端给的" 这条断言在两个值相等时**恒真**,
 *   哪怕前端压根没读后端 —— 它会**假绿**。
 *   ⇒ 做法: 拦截 /api/employees 与 /api/office 的响应, 把 window_days
 *     改成一个**不可能是写死值**的数(23) ⇒ 前端只要还写死 7 就立刻露馅。
 *   ⚠️ 拦的只是**载荷**, HTTP/RBAC/渲染链路全是真的。
 *
 * ⭐ 断言纪律:
 *   · 跨源核对 —— 界面上的数字与后端返回的**同一个字段**对照, 不写死 7/23。
 *   · 请求次数 —— 断言"**恰好 N 次**", 不是"请求成功"。
 *   · 断言"**不该出现的没出现**"(下拉框 / 写死份数 / 实测数)。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 180_000 })

/**
 * ⭐⭐ 一个**不可能是写死值**的窗口。
 *
 * 为什么不能直接用后端当前的 7: 前端此前写死的也正好是 7 ⇒
 * 两边相等时"界面 == 后端"恒真, 哪怕前端压根没读后端字段。
 */
const PROBE_WINDOW_DAYS = 23

/** 让 admin 的页面挂上应用外壳。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/**
 * 拦截名册/办公室响应, 把统计窗口改成一个**不可能被写死**的数。
 *
 * ⚠️ 只改 window_days 与三个计数值 —— 其余字段原样放行。
 *    改写点是**响应载荷**, HTTP/RBAC/渲染链路全是真的。
 */
async function rewriteStatsWindow(page: Page): Promise<void> {
  const patch = (body: unknown): unknown => {
    if (!body || typeof body !== 'object') return body
    const clone = JSON.parse(JSON.stringify(body)) as Record<string, unknown>
    const employees = Array.isArray(clone.employees) ? clone.employees : null
    if (employees) {
      for (const e of employees as Record<string, unknown>[]) {
        if (e && typeof e === 'object' && e.stats && typeof e.stats === 'object') {
          const stats = e.stats as Record<string, unknown>
          stats.window_days = PROBE_WINDOW_DAYS
          // ⭐ 计数也要非零: 名册卡**只在有完成数时**才显示窗口那一项,
          //   计数为 0 时那条断言会**空跑**(什么都没匹配到却"通过")。
          stats.done_7d = 3
          stats.failed_7d = 1
        }
      }
    }
    // 详情接口返回的是**单个员工对象**
    if (clone.stats && typeof clone.stats === 'object') {
      const stats = clone.stats as Record<string, unknown>
      stats.window_days = PROBE_WINDOW_DAYS
      stats.done_7d = 3
      stats.failed_7d = 1
    }
    return clone
  }

  await page.route('**/api/employees', async (route) => {
    const res = await route.fetch()
    const body = await res.json().catch(() => null)
    await route.fulfill({ response: res, json: patch(body) })
  })
  await page.route('**/api/office', async (route) => {
    const res = await route.fetch()
    const body = await res.json().catch(() => null)
    await route.fulfill({ response: res, json: patch(body) })
  })
  await page.route('**/api/office/**', async (route) => {
    const res = await route.fetch()
    const body = await res.json().catch(() => null)
    await route.fulfill({ response: res, json: patch(body) })
  })
}

test.describe('界面不许许诺做不到的事（浏览器级）', () => {
  test('⭐⭐⭐ 文档抽屉: 没有选了不起作用的分组下拉, 也没有写死的份数', async ({ page }) => {
    await openApp(page)
    await gotoView(page, 'docs')

    const strip = page.getByTestId('kb-meta-strip')
    await expect(strip, '文档抽屉没打开(或摘要条没渲染)').toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 8-W: 全部改成**会重试**的断言(toContainText 自带重试) ——
    //   "读一次文本再拿它去判"在负载重时会读到中间态 ⇒ 假红。
    // ⭐ 顺序: **先肯定后否定** —— 否定式放在前面会在文本还没渲染时**空跑通过**。
    // ⭐ 正向: 如实说明它做不到什么
    await expect(strip, '文档抽屉没有如实说明「后端暂无分组能力」⇒ 用户不知道能不能按分组看')
      .toContainText('后端暂无分组能力', { timeout: 20_000 })
    // ⭐ 写死的份数: 后端既没有分组, 也没有"份数"这个概念
    await expect(strip, '分组那一段出现了写死的份数 ⇒ 那些数字是编的').not.toContainText(
      /\d+\s*份/,
      { timeout: 20_000 },
    )
    // ⭐ 选了不起作用的筛选器: antd Select 渲染成 combobox
    expect(
      await strip.locator('[role="combobox"]').count(),
      '分组那一段里还有下拉框 ⇒ 它过滤不了任何东西, 却让用户以为在缩小范围',
    ).toBe(0)
  })

  test('⭐⭐⭐ 开一次通知抽屉, 只打一次 /api/approvals', async ({ page }) => {
    await openApp(page)

    const approvalRequests: string[] = []
    page.on('request', (req) => {
      if (req.url().includes('/api/approvals')) approvalRequests.push(req.url())
    })

    const before = approvalRequests.length
    await page.getByTestId('message-dock-fab').click()
    await expect(page.getByTestId('notification-drawer'), '通知抽屉没打开').toBeVisible({
      timeout: 20_000,
    })
    // ⚠️ 给"第二趟"请求留出机会 —— 缺陷是"多打一次", 不是"不打"。
    await page.waitForTimeout(1500)

    expect(
      approvalRequests.length - before,
      '开一次通知抽屉打了多次 /api/approvals ⇒ 通知 FAB 与抽屉各拉一次',
    ).toBe(1)
  })

  test('⭐⭐⭐ 名册卡的窗口天数 = 后端下发的那个数(不是前端写死的)', async ({ page }) => {
    await rewriteStatsWindow(page)
    await openApp(page)
    await gotoView(page, 'employees')

    // 后端(经拦截改写)给的窗口
    const backendWindow = await page.evaluate(async () => {
      const token = localStorage.getItem('vrstaff_access_token')
      const resp = await fetch('/api/employees', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!resp.ok) return null
      const body = await resp.json()
      const withStats = (body.employees ?? []).find(
        (e: { stats?: { window_days?: number } | null }) => e.stats?.window_days != null,
      )
      return withStats?.stats?.window_days ?? null
    })
    expect(backendWindow, '名册里没有任何员工带 window_days ⇒ 断言锚点错了').not.toBeNull()

    const cards = page.locator('[data-testid^="employee-card-"]')
    await expect(cards.first(), '名册卡没渲染出来').toBeVisible({ timeout: 30_000 })

    // ⭐ 界面上出现的窗口数必须**逐字等于**后端给的(两者不等 ⇒ 前端写死了)
    const shown = await cards.evaluateAll((els) => {
      const found: string[] = []
      for (const el of els) {
        const t = el.textContent ?? ''
        const m = t.match(/(\d+)\s*日完成/)
        if (m) found.push(m[1])
      }
      return found
    })
    // ⭐⭐ 防"空跑假绿": 一条都没匹配到时, 上面的循环等于没跑 ⇒ 断言恒真。
    expect(
      shown.length,
      '名册卡上一个窗口标签都没有 ⇒ 断言锚点漂移了(而不是产品没问题)',
    ).toBeGreaterThan(0)
    // 名册卡只在"有完成数"时显示这一项 ⇒ 全部显示出来的都必须与后端一致
    for (const s of shown) {
      expect(
        Number(s),
        `名册卡显示的窗口(${s} 日)与后端下发的(${backendWindow} 日)对不上 ⇒ 前端写死了窗口`,
      ).toBe(Number(backendWindow))
    }
    // ⭐ 写死的 7 不许出现 (8-W: 改成会重试的断言, 别再"读一次再判")
    await expect(page.locator('body'), '界面上出现了写死的「7 日完成」').not.toContainText(
      /\b7\s*日完成/,
      { timeout: 20_000 },
    )
  })

  test('⭐⭐⭐ 办公室抽屉的窗口天数 = 后端下发的那个数', async ({ page }) => {
    await rewriteStatsWindow(page)
    await openApp(page)
    await gotoView(page, 'office')

    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first(), '工位没渲染出来').toBeVisible({ timeout: 30_000 })
    await desks.first().click()

    const drawer = page.getByTestId('app-drawer-employee')
    await expect(drawer, '员工详情抽屉没打开').toBeVisible({ timeout: 20_000 })
    // ⚠️ 抽屉外壳先出来, **详情内容**是异步拉的 ⇒ 必须等它真的有内容,
    //   否则 innerText 只有标题(症状: 断言读到一个空壳, 像是产品没渲染)。
    await expect(drawer, '抽屉里始终没有员工详情(可能详情请求失败)').toContainText(
      /日完成|日失败/,
      { timeout: 20_000 },
    )

    // ⭐⭐ 8-W: 改成会重试的断言 —— 抽屉里的统计是**异步**写进来的,
    //   "读一次再判"在负载重时会读到中间态 ⇒ 假红。
    // ⭐ 后端给的窗口(经拦截改写)必须**逐字出现**在抽屉里
    await expect(
      drawer,
      `抽屉里没有后端给的窗口(${PROBE_WINDOW_DAYS} 日) ⇒ 抽屉显示的是前端自己写死的窗口`,
    ).toContainText(`${PROBE_WINDOW_DAYS} 日完成`, { timeout: 20_000 })
    await expect(drawer, '抽屉里出现了写死的「7 日完成」').not.toContainText(/\b7\s*日完成/, {
      timeout: 20_000,
    })
  })

  test('⭐⭐ 观测页的守卫报表里没有会腐化的实测数', async ({ page }) => {
    await openApp(page)
    await gotoView(page, 'observability')

    // ⭐ 守卫报表是观测页的**页签**, 默认停在 Trace 链路 ⇒ 必须先切过去。
    //   (不切的话断言锚点根本不存在 —— 症状是"元素没找到", 不是产品坏了。)
    await page.getByText('守卫报表', { exact: true }).click()

    const panel = page.getByTestId('guards-panel')
    await expect(panel, '守卫报表面板没渲染出来').toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 8-W: 改成会重试的断言(面板内容是异步写进来的)
    await expect(
      panel,
      '守卫报表里出现了 pytest 的实测数 ⇒ 面板会拿过期成绩当现状展示',
    ).not.toContainText(/passed|skipped/, { timeout: 20_000 })
    await expect(
      panel,
      '守卫报表里出现了评测成绩 ⇒ 那是某一轮的分数, 不是真值也不是门槛',
    ).not.toContainText(/准确率|覆盖率|脱敏率/, { timeout: 20_000 })
  })
})
