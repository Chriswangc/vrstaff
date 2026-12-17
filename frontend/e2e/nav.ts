/**
 * ============================================================
 * nav.ts — 浏览器级测试的统一视图入口 (S5 单模块 IA)
 * ============================================================
 *
 * 为什么必须有这个文件 (2026-10-27 回归分诊结论):
 *   "导航改版 = 测试入口失明", 与产品代码同权重的第一现场。
 *
 * ⭐ 2026-12-16 S5 工业运维工作台 (单模块 IA —— `src/views.ts` 是唯一真相源):
 *   · 双模块切换器（知识库 / 虚拟员工）已随虚拟员工模块退役 —— 只剩一个模块 `ops`。
 *   · 左栏分组 = 会话 / 运行 / 资产 / 知识 / 语义 / 系统 + 底部「设置」
 *     （`ModuleRail.tsx` 渲染出 `rail-group-<title>` / `rail-view-<view>`）。
 *       chat / tasks / approvals / devices / ontology / alignments / mechanism /
 *       draft-import / observability → 静态条目 `rail-view-<view>`（换画布）
 *       docs（文档） / graph（知识图谱）     → `rail-document-manager` / `rail-graph`
 *                                              （抽屉型视图 —— 开右抽屉，画布不动）
 *       settings                              → 底部 `rail-settings`
 *       extensions / admin / retrieval-config → 设置页内 `settings-entry-*`
 *
 * ⚠️ 导航改版 = 本文件同步改。别在 spec 里硬编码 testid —— 第二真相源必失配。
 */
import type { Page } from '@playwright/test'

/**
 * 窄屏断点 (px) —— 与产品侧 `src/hooks/useNarrowViewport.ts` 同值。
 *
 * 窄屏 (<768px) 下左栏不再是常驻 260px，而是**覆盖层**（position: fixed +
 * 默认 visibility: hidden），要先点顶栏的汉堡钮 (`topnav-menu`) 唤出。
 * ⚠️ 改产品断点时**必须**同时改这里，否则窄屏用例会集体变红。
 */
export const NARROW_BREAKPOINT = 768

/** 左栏静态条目（`rail-view-<view>`）。 */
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

export type RailView = (typeof RAIL_VIEWS)[number]

/** 设置页内的入口（`settings-entry-<view>`）。 */
const SETTINGS_VIEWS = ['extensions', 'admin'] as const
export type SettingsView = (typeof SETTINGS_VIEWS)[number]

/** 抽屉型视图（左栏点开 = 右抽屉，画布不动）。 */
export type DrawerView = 'docs' | 'graph'

/** `gotoView` 接受的全部视图 id。 */
export type NavView = RailView | SettingsView | DrawerView | 'settings' | 'retrieval-config'

async function ensureRailOpen(page: Page): Promise<boolean> {
  const vp = page.viewportSize()
  if (!vp || vp.width > NARROW_BREAKPOINT) return false

  const btn = page.getByTestId('topnav-menu')
  if (!(await btn.isVisible().catch(() => false))) return false

  const rail = page.getByTestId('module-rail')
  if (await rail.isVisible().catch(() => false)) return true

  await btn.click()
  await rail.waitFor({ state: 'visible', timeout: 10_000 })
  return true
}

/**
 * 等元素出现再点（带超时的 waitFor → 再点）。
 * 窄屏下左栏是覆盖层 ⇒ 先用短探针试一次，不中就唤出覆盖层再等满 timeout。
 */
async function clickWhenReady(page: Page, testId: string, timeout = 30_000): Promise<void> {
  const loc = page.getByTestId(testId)
  const vp = page.viewportSize()
  const narrow = !!vp && vp.width <= NARROW_BREAKPOINT
  try {
    await loc.waitFor({ state: 'visible', timeout: narrow ? 2_000 : timeout })
  } catch (err) {
    if (!(await ensureRailOpen(page))) throw err
    await loc.waitFor({ state: 'visible', timeout })
  }
  await loc.click()
}

/** 打开设置页（底部 `rail-settings`）。 */
export async function openSettings(page: Page): Promise<void> {
  await clickWhenReady(page, 'rail-settings')
  await page.getByTestId('settings-page').waitFor({ state: 'visible', timeout: 30_000 })
}

/** 回到对话画布（`rail-view-chat`）。 */
export async function gotoChat(page: Page): Promise<void> {
  await clickWhenReady(page, 'rail-view-chat')
  await page.getByPlaceholder('输入您的问题...').first().waitFor({ state: 'visible', timeout: 30_000 })
}

/**
 * 去某个视图。
 *
 *   · 画布视图 → 左栏静态条目 `rail-view-<view>`
 *   · 抽屉视图 → 左栏知识分组里的条目（画布不动）
 *   · 设置区   → 左栏底部「设置」→ 设置页内入口 `settings-entry-*`
 */
export async function gotoView(page: Page, view: NavView): Promise<void> {
  if ((RAIL_VIEWS as readonly string[]).includes(view)) {
    await clickWhenReady(page, `rail-view-${view}`)
    return
  }
  switch (view) {
    case 'docs': {
      const vp = page.viewportSize()
      if (vp && vp.width <= NARROW_BREAKPOINT) await ensureRailOpen(page)
      await clickWhenReady(page, 'rail-document-manager')
      return
    }
    case 'graph': {
      const vp = page.viewportSize()
      if (vp && vp.width <= NARROW_BREAKPOINT) await ensureRailOpen(page)
      await clickWhenReady(page, 'rail-graph')
      return
    }
    case 'settings':
      await openSettings(page)
      return
    case 'extensions':
    case 'admin':
      await openSettings(page)
      await clickWhenReady(page, `settings-entry-${view}`)
      return
    case 'retrieval-config':
      await openSettings(page)
      await clickWhenReady(page, 'settings-entry-drawer-retrieval-config')
      return
    default:
      throw new Error(`gotoView: 未知视图 ${String(view)}`)
  }
}

/** 点左栏知识分组里的某份文档（`rail-doc-<id>`）→ 右抽屉预览。 */
export async function gotoDocument(page: Page, docId: string): Promise<void> {
  const vp = page.viewportSize()
  if (vp && vp.width <= NARROW_BREAKPOINT) await ensureRailOpen(page)
  await clickWhenReady(page, `rail-doc-${docId}`)
}

/** 断言左栏分组标题可见（`rail-group-<title>`：会话 / 运行 / 资产 / 知识 / 语义 / 系统）。 */
export function railGroup(page: Page, title: string) {
  return page.getByTestId(`rail-group-${title}`)
}
