/**
 * e2e/nav.ts — 浏览器级测试的 URL 导航 helper
 *
 * M05 起菜单由 config/navigation.ts 声明并由 AppSidebar 渲染：条目是 `nav-<view>`，
 * 窄屏从顶栏 `sidebar-toggle` 唤出导航抽屉。
 */

import { expect, type Page } from '@playwright/test'

/** 与 useNarrowViewport.ts 同值。 */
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

export async function openSettings(page: Page): Promise<void> {
  await clickWhenReady(page, 'nav-settings')
  await page.getByTestId('settings-page').waitFor({ state: 'visible', timeout: 30_000 })
}

export async function gotoChat(page: Page): Promise<void> {
  await clickWhenReady(page, 'nav-chat')
  await page.getByPlaceholder('输入您的问题...').first().waitFor({ state: 'visible', timeout: 30_000 })
}

export async function gotoView(page: Page, view: NavView): Promise<void> {
  if (view === 'retrieval-config') {
    await openSettings(page)
    await clickWhenReady(page, 'settings-entry-drawer-retrieval-config')
    return
  }
  if (!(NAV_VIEWS as readonly string[]).includes(view)) {
    throw new Error(`gotoView: 未知视图 ${String(view)}`)
  }
  await clickWhenReady(page, `nav-${view}`)
}

export function sidebarGroup(page: Page, id: string) {
  return page.getByTestId(`nav-group-${id}`)
}

export async function expectActiveUrl(page: Page, path: string): Promise<void> {
  await expect(page).toHaveURL((url) => url.pathname === path)
}
