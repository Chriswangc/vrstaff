/**
 * ============================================================
 * extensions.spec.ts — 拓展页：**只读清单**（浏览器级）
 * ============================================================
 *
 * ⭐ 切片 2 · 2d（规约决策 49 / 65 / 80）之后，这一页的性质变了：
 *   它不再是"改绑定 = 改员工能力"的入口（写接口已下线），而是
 *   **包里声明的 server 的只读清单** ⇒ 页面必须诚实地显示四件事：
 *   **server / 绑定岗位 / 风险档 / 探活结果**。
 *
 * ⚠️ 为什么"界面不许说谎"要在浏览器级再钉一次:
 *   前端单测守的是**映射函数**（extensionStatus.test.ts），
 *   而这里守的是**渲染出来的那一格** —— 后端给 unknown 时，
 *   表格里绝不能出现「运行中」。
 *
 * ⚠️ 断言用 server 的**显示名**而不是 id: 页面渲染的是 name,
 *   而 name 是用户真正读到的标识; 用 id 断言等于测了一个用户看不见的属性。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })

/**
 * 状态词汇 → 界面文案。
 *
 * ⭐ 与后端 `app/api/extensions.py` 的 STATUS_* 一一对应，
 *   与前端 `extensionStatus.ts` 同源 —— 三处漂移会让界面显示错的档。
 */
const STATUS_LABEL: Record<string, string> = {
  active: '运行中',
  unavailable: '不可用',
  error: '错误',
  unknown: '未检测',
}

interface ExtensionRow {
  id: string
  name: string
  risk: string
  bound_roles: string[]
  status: string
}

async function listExtensions(request: APIRequestContext): Promise<ExtensionRow[]> {
  const body = await apiGet<{ extensions: ExtensionRow[] }>(request, '/api/extensions')
  return body.extensions ?? []
}

async function openExtensions(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'extensions')
  await expect(page.locator('.ant-table').first()).toBeVisible({ timeout: 20_000 })
}

test.describe('拓展（浏览器级）', () => {
  test('列表里出现**包里声明的** server（默认 IT 包 ⇒ IT 取证工具）', async ({
    page,
    request,
  }) => {
    const rows = await listExtensions(request)
    expect(rows.length, '激活的包一个 server 都没声明 ⇒ 这条用例证明不了任何事').toBeGreaterThan(0)

    await openExtensions(page)
    for (const row of rows) {
      await expect(page.getByText(row.name, { exact: false }).first()).toBeVisible({
        timeout: 15_000,
      })
    }
  })

  test('拓展页列出决策 49 的四件事：名称 / 绑定岗位 / 风险档 / 状态', async ({ page }) => {
    await openExtensions(page)
    for (const col of ['名称', '绑定岗位', '风险档', '状态']) {
      await expect(page.getByRole('columnheader', { name: col })).toBeVisible({ timeout: 15_000 })
    }
  })

  test('⭐ 风险档**直接显示**在列表里（不再是"只藏在 JSON 里"的可见性缺口）', async ({
    page,
    request,
  }) => {
    const rows = await listExtensions(request)
    await openExtensions(page)
    for (const row of rows) {
      const line = page.getByRole('row').filter({ hasText: row.name }).first()
      await expect(line).toBeVisible({ timeout: 20_000 })
      await expect(line).toContainText(row.risk, { timeout: 10_000 })
    }
  })

  test('⭐ 绑定岗位列显示**包里声明的**岗位', async ({ page, request }) => {
    const rows = await listExtensions(request)
    await openExtensions(page)
    for (const row of rows) {
      const line = page.getByRole('row').filter({ hasText: row.name }).first()
      await expect(line).toBeVisible({ timeout: 20_000 })
      for (const role of row.bound_roles) {
        await expect(line).toContainText(role, { timeout: 10_000 })
      }
    }
  })

  test('⭐ 页面**没有写入口**（只读清单：没有添加/编辑/删除/启停）', async ({ page }) => {
    await openExtensions(page)
    // 写接口已下线（决策 80）⇒ 页面不许再留这些入口 ——
    // 留着就是"假开关"：点一下要么报错，要么改的是一份没人读的假状态。
    await expect(page.getByRole('button', { name: /添加/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /^编辑/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /^删除/ })).toHaveCount(0)
    await expect(page.locator('.ant-switch')).toHaveCount(0)
  })

  test('⭐ 状态列显示的是后端给的那一档（界面不许说谎）', async ({ page, request }) => {
    const rows = await listExtensions(request)
    await openExtensions(page)
    for (const row of rows) {
      const expected = STATUS_LABEL[row.status]
      expect(expected, `后端给了没见过的状态 ${row.status}`).toBeTruthy()
      const line = page.getByRole('row').filter({ hasText: row.name }).first()
      await expect(line).toBeVisible({ timeout: 20_000 })
      await expect(line).toContainText(expected, { timeout: 20_000 })
      // ⭐ 没探过活时**绝不能**显示「运行中」
      if (row.status === 'unknown') {
        await expect(line).not.toContainText('运行中')
      }
    }
  })

  test('⭐ 点「检测」→ 抽屉列出可用工具 → 状态列变「运行中」', async ({ page, request }) => {
    const rows = await listExtensions(request)
    const target = rows[0]
    expect(target, '包里一个 server 都没声明 ⇒ 这条用例证明不了任何事').toBeTruthy()

    await openExtensions(page)
    const line = page.getByRole('row').filter({ hasText: target.name }).first()
    await expect(line).toBeVisible({ timeout: 20_000 })

    await line.getByRole('button', { name: /^检测 / }).click()

    // 抽屉: 说清"到底测出了什么" —— 连通性 + 可用工具清单
    const drawer = page.locator('.ant-drawer-content')
    await expect(drawer).toBeVisible({ timeout: 30_000 })
    // ⚠️ 断言的是**内容**而不是某句固定文案:
    //   后端给的是"MCP 可达, 发现 N 个工具: ..."这种带实测信息的句子,
    //   写死"检测通过"这种字面量, 改个措辞就红, 却没验到任何东西。
    await expect(drawer).toContainText('MCP 可达', { timeout: 30_000 })

    // 关掉抽屉 → 状态列必须变成「运行中」(探活结论已落库并回读)
    await page.keyboard.press('Escape')
    await expect(drawer).toBeHidden({ timeout: 15_000 })
    await expect(line).toContainText('运行中', { timeout: 30_000 })
  })
})
