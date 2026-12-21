/**
 * e2e/shell.spec.ts — DocCRM 对齐后的应用外壳
 *
 * 覆盖八个菜单组里的现有页面：菜单由权限过滤、点击写 URL、刷新后仍停留原页，
 * 顶栏标题与当前菜单项同步；旧 rail/topnav testid 不复活。
 */

import { test, expect, type Page, type ConsoleMessage } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView, type NavView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

interface PageFaults {
  pageErrors: string[]
  consoleErrors: string[]
  badResponses: string[]
}

function watchFaults(page: Page): PageFaults {
  const faults: PageFaults = { pageErrors: [], consoleErrors: [], badResponses: [] }
  page.on('pageerror', (error) => faults.pageErrors.push(String(error)))
  page.on('console', (message: ConsoleMessage) => {
    if (message.type() === 'error') faults.consoleErrors.push(message.text())
  })
  page.on('response', (response) => {
    if (response.status() >= 400 && !response.url().includes('favicon')) {
      faults.badResponses.push(`${response.status()} ${response.url()}`)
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

const ROUTES: Array<{ view: NavView; path: string; title: string }> = [
  { view: 'workspace', path: '/workspace', title: '工作台' },
  { view: 'chat', path: '/ai', title: 'AI 工作台' },
  { view: 'docs', path: '/documents', title: '文档资料库' },
  { view: 'devices', path: '/ops/devices', title: '设备台账' },
  { view: 'graph', path: '/knowledge-graph', title: '知识图谱' },
  { view: 'ontology', path: '/ontology', title: '本体契约 · 对象与约束' },
  { view: 'alignments', path: '/ontology/alignments', title: '对齐复核' },
  { view: 'mechanism', path: '/mechanism', title: '机理规则' },
  { view: 'draft-import', path: '/ontology/draft-import', title: 'AO 离线初稿导入' },
  { view: 'approvals', path: '/approvals/inbox', title: '审批中心' },
  { view: 'tasks', path: '/system/agent-tasks', title: '智能体任务' },
  { view: 'observability', path: '/system/observability', title: '审计与观测' },
  { view: 'settings', path: '/admin/settings', title: '设置' },
  { view: 'extensions', path: '/admin/extensions', title: '拓展' },
  { view: 'admin', path: '/admin/users', title: '用户与角色' },
]

test.describe('一致化后的应用外壳', () => {
  test('六域主导航、当前域高亮与旧外壳清退', async ({ page }) => {
    await page.goto('/')
    await expect(page).toHaveURL(/\/workspace$/)
    await expect(page.getByTestId('workspace-page')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('app-sidebar')).toBeVisible()
    await expect(page.getByTestId('app-header-title')).toHaveText('工作台')

    for (const [id, title] of [
      ['overview', '统一概览'],
      ['equipment', '设备运维'],
      ['customer', '客户经营'],
      ['finance', '合同与回款'],
      ['automation', '知识与自动化'],
      ['governance', '治理与系统'],
    ]) {
      await expect(page.getByTestId('nav-domain-' + id)).toContainText(title)
    }
    await expect(page.getByTestId('nav-domain-overview')).toHaveAttribute('aria-current', 'page')
    await expect(page.getByTestId('notification-bell')).toBeVisible()
    await expect(page.getByRole('button', { name: /账号：/ })).toBeVisible()

    for (const old of ['module-rail', 'topnav', 'topnav-menu', 'message-dock', 'rail-settings']) {
      await expect(page.getByTestId(old)).toHaveCount(0)
    }
  })

  test('每个菜单项直达且刷新后保持，标题与选中项同步', async ({ page }) => {
    test.setTimeout(120_000)
    const faults = watchFaults(page)
    await page.goto('/workspace')
    await expect(page.getByTestId('app-sidebar')).toBeVisible({ timeout: 20_000 })

    for (const route of ROUTES) {
      await gotoView(page, route.view)
      await expect(page).toHaveURL((url) => url.pathname === route.path)
      await expect(page.getByTestId('app-header-title')).toHaveText(route.title)
      const active = route.view === 'workspace' ? 'nav-domain-overview' : 'nav-' + route.view
      await expect(page.getByTestId(active)).toHaveAttribute('aria-current', 'page')

      await page.reload()
      await expect(page.getByTestId('app-header-title')).toHaveText(route.title, { timeout: 20_000 })
      await expect(page).toHaveURL((url) => url.pathname === route.path)
      await expect(page.getByTestId(active)).toHaveAttribute('aria-current', 'page')
    }

    expect(faultReport(faults)).toBe('')
  })
})
