/** 浏览器回归导航 helper：先进入业务域，再点击域内页面。 */

import { expect, type Page } from '@playwright/test'

export const NARROW_BREAKPOINT = 768

const NAV_VIEWS = [
  'workspace',
  'chat',
  'tasks',
  'approvals',
  'devices',
  'docs',
  'graph',
  'ontology',
  'alignments',
  'mechanism',
  'draft-import',
  'observability',
  'settings',
  'extensions',
  'admin',
] as const

export type NavView = (typeof NAV_VIEWS)[number] | 'retrieval-config'
type DomainId = 'overview' | 'equipment' | 'customer' | 'finance' | 'automation' | 'governance'

const DOMAIN_BY_VIEW: Record<Exclude<NavView, 'retrieval-config'>, DomainId> = {
  workspace: 'overview',
  devices: 'equipment',
  approvals: 'finance',
  chat: 'automation',
  docs: 'automation',
  graph: 'automation',
  ontology: 'automation',
  alignments: 'automation',
  mechanism: 'automation',
  'draft-import': 'automation',
  tasks: 'governance',
  observability: 'governance',
  settings: 'governance',
  extensions: 'governance',
  admin: 'governance',
}

async function ensureSidebarOpen(page: Page): Promise<boolean> {
  const viewport = page.viewportSize()
  if (!viewport || viewport.width > NARROW_BREAKPOINT) return false
  const toggle = page.getByTestId('sidebar-toggle')
  if (!(await toggle.isVisible().catch(() => false))) return false
  if (await page.getByTestId('app-sidebar').isVisible().catch(() => false)) return true
  await toggle.click()
  await page.getByTestId('app-sidebar').waitFor({ state: 'visible', timeout: 10_000 })
  return true
}

async function clickWhenReady(page: Page, testId: string, timeout = 30_000): Promise<void> {
  const target = page.getByTestId(testId)
  const viewport = page.viewportSize()
  const narrow = !!viewport && viewport.width <= NARROW_BREAKPOINT
  try {
    await target.waitFor({ state: 'visible', timeout: narrow ? 2_000 : timeout })
  } catch (error) {
    if (!(await ensureSidebarOpen(page))) throw error
    await target.waitFor({ state: 'visible', timeout })
  }
  await target.click()
}

async function openView(page: Page, view: Exclude<NavView, 'retrieval-config'>): Promise<void> {
  if (view === 'workspace') {
    await clickWhenReady(page, 'nav-domain-overview')
    return
  }
  const item = page.getByTestId('nav-' + view)
  if (await item.isVisible().catch(() => false)) {
    await item.click()
    return
  }
  const domain = DOMAIN_BY_VIEW[view]
  await clickWhenReady(page, 'nav-domain-' + domain)
  await item.waitFor({ state: 'visible', timeout: 30_000 })
  await item.click()
}

export async function openSettings(page: Page): Promise<void> {
  await openView(page, 'settings')
  await page.getByTestId('settings-page').waitFor({ state: 'visible', timeout: 30_000 })
}

export async function gotoChat(page: Page): Promise<void> {
  await openView(page, 'chat')
  await page.getByPlaceholder('输入您的问题...').first().waitFor({ state: 'visible', timeout: 30_000 })
}

export async function gotoView(page: Page, view: NavView): Promise<void> {
  if (view === 'retrieval-config') {
    await openSettings(page)
    await clickWhenReady(page, 'settings-entry-drawer-retrieval-config')
    return
  }
  if (!(NAV_VIEWS as readonly string[]).includes(view)) {
    throw new Error('gotoView: 未知视图 ' + String(view))
  }
  await openView(page, view)
}

export function sidebarGroup(page: Page, id: string) {
  return page.getByTestId('nav-group-' + id)
}

export async function expectActiveUrl(page: Page, path: string): Promise<void> {
  await expect(page).toHaveURL((url) => url.pathname === path)
}
