/**
 * ============================================================
 * graphNeighborTitle.ts — 节点抽屉里"关联节点"的标题文案
 * ============================================================
 *
 * ⭐ 为什么要单独一个模块(而不是把函数留在 GraphView.tsx 里):
 *   GraphView.tsx 顶层 import 了 @antv/g6 ⇒ 在 jsdom 里 import 它
 *   就等于把画布拖进单测(重且脆)。这条文案是**纯函数** —— 抽出来
 *   就能被直接断言, 不碰画布。
 *   (与 graphStatsTitle.ts 同款理由, 同款做法。)
 *
 * ⚠⭐ 这条文案守的是 8-U (2026-10-31) 的 P2 缺陷:
 *   后端 neighbors 列表有 LIMIT 50, 而 `neighbors_total` 才是
 *   **权限过滤后的真实条数**。旧写法拿 `neighbors.length` 当"关联节点
 *   总数" ⇒ 关联超过 50 条时, 标题「关联节点（50）」是一句**假话**
 *   (读的人会以为一共就 50 个关联)。
 *
 * ⚠ 三种形态必须**可区分**:
 *   · total > shown → "共 N 条 · 只显示前 M 条"(**截断了**, 必须说出来)
 *   · total == shown → "共 N 条"(没截断, 不必啰嗦)
 *   · total 为 null/undefined → 退回显示条数(后端没下发总数时
 *     **不假装知道总数** —— 与"算不出来 ≠ 算出来是 0"同款纪律)
 */

export interface NeighborTotalInput {
  /** 这一页**实际显示**的关联节点条数** */
  shown: number
  /** 权限过滤后的真实条数; 算不出来时是 null/undefined(不是 0) */
  total?: number | null
}

/**
 * 关联节点标题里的那串数字。
 *
 * ⚠ 可见文本必须让读者**能分辨自己看到的是不是全部** ——
 *   截断了就说截断了, 算不出来就说只知道这么多。
 */
export function buildNeighborTotalText(input: NeighborTotalInput): string {
  const shown = input.shown
  const total = input.total
  if (total == null) return String(shown)
  if (total > shown) return `共 ${total} 条 · 只显示前 ${shown} 条`
  return `共 ${total} 条`
}
