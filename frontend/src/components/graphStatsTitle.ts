/**
 * ============================================================
 * graphStatsTitle.ts — 图谱工具条 tooltip 里的"全量"文案
 * ============================================================
 *
 * ⭐ 为什么要单独一个模块(而不是把函数留在 GraphView.tsx 里):
 *   GraphView.tsx 顶层 import 了 @antv/g6 ⇒ 在 jsdom 里 import 它
 *   就等于把画布拖进单测(重且脆)。而这条文案是**纯函数** ——
 *   抽出来就能被直接断言, 不碰画布。
 *
 * ⚠⭐ 这条文案守的是 G-19 (2026-10-30 批次 8-N):
 *   后端 stats.node_count 是**截断后**的数(limit=300),
 *   stats.total_node_count 才是可见节点的**真实总数**。
 *   旧写法 `全量 ${node_count}` 在节点超过 300 时那个"全量"是假的,
 *   而且毫无提示 —— 读者无从判断自己看到的是不是全图。
 *
 * ⚠ 三种形态必须**可区分**:
 *   · truncated=true  → "共 N 个节点, 当前只加载了前 M 个"(**截断了**)
 *   · total=null     → "节点总数未知"(没算出来 —— 不能编一个数)
 *   · 其它           → "全量 N 个节点 · M 条关系"
 */

export interface GraphStatsInput {
  /** 实际加载出来的节点数(含经边补录的 dst) */
  node_count?: number
  /** 实际加载出来的边数 */
  edge_count?: number
  /** 可见节点的真实总数; 算不出来时是 null(不是 0) */
  total_node_count?: number | null
  /** total_node_count > node_count; 算不出来时是 null */
  truncated?: boolean | null
}

/**
 * 工具条 tooltip 的文案。
 *
 * ⚠ 可见文本(画布上那个 "N 节点 · M 关系")是**筛选后**的数, 与这里的
 *   "全量"是两个口径 —— 一个是"现在画出来的", 一个是"图谱里一共有的"。
 */
export function buildGraphStatsTitle(stats: GraphStatsInput | undefined | null): string {
  const loaded = stats?.node_count ?? 0
  const edges = stats?.edge_count ?? 0
  const total = stats?.total_node_count

  if (stats?.truncated === true) {
    return `图谱共 ${total ?? '?'} 个节点, 当前只加载了前 ${loaded} 个 —— 其余节点与关系未加载`
  }
  if (total === null || total === undefined) {
    return `已加载 ${loaded} 个节点 · ${edges} 条关系(节点总数未知)`
  }
  return `全量 ${total} 个节点 · ${edges} 条关系`
}
