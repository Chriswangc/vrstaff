/** M10 浏览器回归：知识与系统管理页的模板承载、直达刷新与角色整页。 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 180_000 })

const PAGES = [
  ['/ontology', '本体契约 · 对象与约束'],
  ['/ontology/alignments', '对齐复核'],
  ['/mechanism', '机理规则'],
  ['/ontology/draft-import', 'AO 离线初稿导入'],
  ['/knowledge-graph', '知识图谱'],
  ['/admin/users', '用户与角色'],
  ['/admin/teams', '用户与角色'],
  ['/admin/roles', '用户与角色'],
  ['/admin/roles/role_admin', '用户与角色'],
  ['/system/agent-tasks', '智能体任务'],
  ['/system/observability', '审计与观测'],
  ['/admin/extensions', '拓展'],
  ['/admin/settings', '设置'],
] as const

test.describe('知识与系统管理 · M10 页面模板', () => {
  test('13 个目标路由直达、模板原语可见且刷新保持', async ({ page }) => {
    for (const [path, title] of PAGES) {
      await page.goto(path)
      await expect(page.getByTestId('app-header-title')).toHaveText(title)
      await expect(page.getByTestId('ui-page-header')).toBeVisible()
      await expect(page.getByTestId('ui-page').first()).toBeVisible()
      await expect(page.getByTestId('ui-panel').first()).toBeVisible()
      await page.reload()
      await expect(page.getByTestId('ui-page-header')).toBeVisible({ timeout: 20_000 })
      await expect(page).toHaveURL((url) => url.pathname === path)
    }
  })

  test('角色整页可从列表进入，权限/数据范围/成员/审计四个页签可用', async ({ page }) => {
    await page.goto('/admin/roles')
    const row = page.locator('tr').filter({ hasText: 'admin' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })
    await row.getByRole('link', { name: '详情' }).click()
    await expect(page).toHaveURL(/\/admin\/roles\/role_admin$/)
    await expect(page.getByRole('heading', { name: '角色 · admin' })).toBeVisible()
    await expect(page.getByTestId('role-detail-permissions')).toBeVisible()

    await page.getByText('数据范围', { exact: true }).click()
    await expect(page.getByTestId('role-detail-scopes')).toBeVisible()
    await page.getByText(/成员 \(/).click()
    await expect(page.getByLabel(/成员 \(/).getByTestId('ui-data-table')).toBeVisible()
    await page.getByText('审计', { exact: true }).click()
    await expect(page.getByRole('tabpanel', { name: '审计' }).getByTestId('ui-data-table')).toBeVisible()
  })
})
