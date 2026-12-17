/**
 * ============================================================
 * shell/navigation.ts — "去某处"的纯解析 (2026-12-16 S5 单模块 IA)
 * ============================================================
 *
 * ⭐ 为什么抽成纯函数:
 *   新 IA 有两条互相牵制的规则 —— 画布 vs 抽屉、设置区不切模块。
 *   如果这些规则只活在 App.tsx 的 useCallback 里, 它们就**没法被单测钉住**:
 *   守卫只能去渲染整个 App, 而 App 要登录态、要一堆 store, 测不起。
 *
 *   抽成纯函数后, 守卫直接对 14 个 view id 逐个断言解析结果 ——
 *   这也是"可达性契约"(views.ts)能被机械核对的前提。
 *
 * ⭐ 两条规则:
 *   1. **抽屉型视图**(docs / graph)永远**不换画布** —— 它们开右抽屉。
 *   2. **设置区视图**(settings / extensions / admin)归属 null ⇒ 不切模块。
 */

import { VIEWS, moduleOf, type Module, type View } from '../views'
import type { DrawerKind, DrawerPayload } from '../stores/drawer'

export interface NavResolution {
  /** 目标模块 */
  module: Module
  /** 要换成的画布视图; null = 画布不变 (只开抽屉) */
  canvas: View | null
  /** 要开的抽屉; null = 不开抽屉 */
  drawer: Exclude<DrawerKind, null> | null
  /** 抽屉载荷 */
  drawerPayload: DrawerPayload
}

/**
 * 解析一次"去某处"的结果。
 *
 * @param view           目标视图
 * @param currentModule  当前所在模块 (设置区视图不切模块时用它兜底)
 * @param pendingDocId   引用来源跳过来的文档 id (仅 docs 用)
 */
export function resolveNavigation(
  view: View,
  currentModule: Module,
  pendingDocId?: string | null,
): NavResolution {
  const module = moduleOf(view, currentModule)

  // 抽屉型视图: docs / graph —— 开抽屉, 画布不动
  if (VIEWS[view].nav === 'drawer') {
    const drawer = view === 'docs' ? 'document' : 'graph'
    return {
      module,
      canvas: null,
      drawer,
      drawerPayload: view === 'docs' && pendingDocId ? { docId: pendingDocId } : {},
    }
  }

  return { module, canvas: view, drawer: null, drawerPayload: {} }
}
