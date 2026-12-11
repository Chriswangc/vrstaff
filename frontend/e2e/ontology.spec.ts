/**
 * ============================================================
 * ontology.spec.ts — 本体模块的浏览器级回归 (2026-12-10)
 * ============================================================
 *
 * ⭐ 守的是**用户会怎么读**:
 *   ① 左栏的「本体」入口真能进到本体画布 (入口可达 = 可达性契约的落地)
 *   ② AO 没配 / 不可达 ⇒ 状态条**如实**说「AO 不可达」, 并把后端给的 reason 原样显示
 *   ③ 术语取不到 ⇒ 说「取不到」, **不说**「还没有术语」
 *      (这是「取不到 ≠ 没有」那条纪律在本模块的落点)
 *   ④ 点「详情」开的是**本体详情抽屉** (不是别的抽屉), 标题取自注册表
 *
 * ⚠️ 为什么用 `page.route` 造数据而不是依赖真的 AO:
 *   本机 / CI 的 AO 是**旁路服务**, 它在不在、里面有没有术语都不确定
 *   ⇒ 依赖它 = 这条用例的成败取决于环境 ⇒ 「skip ≠ 通过」的温床。
 *   ⇒ 这里把**前端自己的两种口径**都造出来 (取不到 / 真的没有) 来验。
 *
 * ⚠️ 断言纪律:
 *   · 画布断言限定在 `.view-enter` (左栏永远在外面);
 *   · 抽屉走 portal ⇒ 用 `app-drawer-ontology-detail` 这个 testid 限定;
 *   · antd 会给**双汉字**按钮插空格 ⇒ 双汉字用正则匹配。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 120_000 })

/** 画布 (antd Content 上的 .view-enter) —— 左栏在它**外面**。 */
function canvas(page: Page) {
  return page.locator('.view-enter')
}

/** 让某个端点**失败** (只按 pathname 判 —— glob 会误伤 vite 的源码模块)。 */
async function failApi(page: Page, pathname: string, status = 503): Promise<string[]> {
  const hits: string[] = []
  await page.route(
    (url) => url.pathname === pathname,
    async (route) => {
      hits.push(new URL(route.request().url()).pathname)
      await route.fulfill({
        status,
        contentType: 'application/json',
        // ⭐ 本体端点的错误体不是 {detail} ⇒ 这里按**真实形状**造,
        //   让前端解析器走的就是生产路径。
        body: JSON.stringify({
          error: 'ontology_not_configured',
          hint: 'AO_BASE_URL / AO_API_TOKEN 至少缺一个',
        }),
      })
    },
  )
  return hits
}

/** 让某个端点返回一份**自定义载荷** (200)。 */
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

/** 让 admin 的页面挂上应用外壳。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

test.describe('本体 · 入口与状态条', () => {
  test('⭐⭐ 左栏的「本体」入口能进到本体画布', async ({ page }) => {
    await openApp(page)
    await gotoView(page, 'ontology')

    await expect(canvas(page).getByTestId('ontology-status-bar')).toBeVisible({
      timeout: 30_000,
    })
    // 术语 / 数据源两个页签都在
    await expect(canvas(page).getByRole('tab', { name: '术语' })).toBeVisible()
    await expect(canvas(page).getByRole('tab', { name: '数据源' })).toBeVisible()
  })

  test('⭐⭐ AO 没配 / 不可达 ⇒ 状态条如实说「AO 不可达」, 且 reason 原样显示', async ({
    page,
  }) => {
    await openApp(page)
    await gotoView(page, 'ontology')

    const bar = canvas(page).getByTestId('ontology-status-bar')
    await expect(bar).toBeVisible({ timeout: 30_000 })
    // ⚠️ 本机没有 AO ⇒ reachable=false ⇒ 界面必须说「AO 不可达」
    await expect(bar.getByText('AO 不可达')).toBeVisible()
    await expect(bar.getByText('AO 可达')).toHaveCount(0)
    // reason 是**后端给的真话** ⇒ 原样显示, 不许被界面改写
    await expect(canvas(page).getByTestId('ontology-status-reason')).toBeVisible()
  })
})

test.describe('本体 · 「取不到」与「没有」必须分开', () => {
  test('⭐⭐⭐ 术语取不到 ⇒ 说「取不到」, 不说「还没有术语」', async ({ page }) => {
    const hits = await failApi(page, '/api/ontology/terms')
    await openApp(page)
    await gotoView(page, 'ontology')

    const view = canvas(page)
    await expect(view.getByText('取不到这份数据')).toBeVisible({ timeout: 30_000 })
    // ⭐⭐ 关键: 那句「还没有术语」是**假话** (真相是"没取到") ⇒ 不许出现
    await expect(view.getByText('还没有术语。')).toHaveCount(0)
    // 拦截必须真的命中了 (否则"断言失败"分不清是界面坏了还是拦截没命中)
    expect(hits.length, '拦截没有命中 /api/ontology/terms ⇒ 这条用例没测到东西').toBeGreaterThan(0)
  })

  test('⭐⭐ 真的没有术语 ⇒ 「还没有术语」照常出现 (不能把正常也改成取不到)', async ({
    page,
  }) => {
    await fulfillApi(page, '/api/ontology/terms', { terms: [], total: 0 })
    await openApp(page)
    await gotoView(page, 'ontology')

    const view = canvas(page)
    await expect(view.getByText('还没有术语。')).toBeVisible({ timeout: 30_000 })
    await expect(view.getByText('取不到这份数据')).toHaveCount(0)
  })
})

test.describe('本体 · 详情抽屉', () => {
  test('⭐⭐⭐ 点「详情」开的是本体详情抽屉, 标题取自注册表', async ({ page }) => {
    await fulfillApi(page, '/api/ontology/terms', {
      terms: [{ term_id: 't1', name: '订单', description: '订单实体' }],
      total: 1,
    })
    await fulfillApi(page, '/api/ontology/terms/t1', {
      data: { term_id: 't1', name: '订单', description: '订单实体' },
    })
    await openApp(page)
    await gotoView(page, 'ontology')

    const view = canvas(page)
    // ⚠️ 必须 **exact**: 描述格是「订单实体」, 子串匹配会同时命中两格 ⇒ strict mode 违规
    //    （这不是产品缺陷 —— 表格本来就该同时显示名称与描述）
    const nameCell = view.getByText('订单', { exact: true })
    await expect(nameCell).toBeVisible({ timeout: 30_000 })

    // ⚠️ antd 会给**双汉字**按钮插空格 ⇒ 用正则
    const row = nameCell.locator('xpath=ancestor::tr')
    await row.getByText(/详\s*情/).click()

    const drawer = page.getByTestId('app-drawer-ontology-detail')
    await expect(drawer).toBeVisible({ timeout: 30_000 })
    await expect(page.locator('.ant-drawer-title')).toHaveText('本体详情')
    // 抽屉正文里真的有这个术语 (不是只有一个空标题)
    // ⚠️ 同样用 exact —— 抽屉里名称与描述都在
    await expect(drawer.getByText('订单', { exact: true })).toBeVisible()
  })
})
