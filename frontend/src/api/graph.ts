/**
 * api/graph.ts — 知识图谱 API (走 client.ts → 自动 Authorization + 401 refresh)
 */
import { request } from './client'

export interface GraphNode {
  id: string
  name?: string
  label: string
}

export interface GraphEdge {
  source: string
  target: string
  type: string
}

export interface GraphData {
  nodes: GraphNode[]
  edges: GraphEdge[]
  /**
   * ⭐ stats 的四个数各是什么 (2026-10-30 批次 8-N, G-19):
   *   · node_count       —— **实际加载出来**的节点数(含经边补录的 dst)
   *   · edge_count       —— 实际加载出来的边数
   *   · total_node_count —— 可见节点的**真实总数**(与 node_count 同一个谓词);
   *                          算不出来时是 null(不是 0 —— 0 会被读成"图谱是空的")
   *   · truncated        —— total_node_count > node_count, 即"有节点没加载";
   *                          算不出来时是 null
   *
   * ⚠ node_count **不是** total_node_count: 节点数超过 limit(300) 时.
   *   前者是截断后的数。界面把它标成"全量"就是在撒谎(G-19)。
   */
  stats?: {
    node_count?: number
    edge_count?: number
    total_node_count?: number | null
    truncated?: boolean | null
  }
}

export interface NodeDetail {
  node: Record<string, any>
  label: string
  neighbors: Array<{
    name: string
    label: string
    relation: string
    direction: 'out' | 'in'
  }>
  /**
   * ⭐⭐ 权限过滤后的**真实条数**(2026-10-31 批次 8-U)。
   *
   * ⚠️ `neighbors` 只取**前 50 条**(后端 LIMIT)⇒ 此前界面把
   *   `neighbors.length` 当"关联节点总数"⇒ 超过 50 条时那是一句假话。
   *   ⇒ 标题用这个总数; 真的被截断时要说"只显示前 N 条"。
   */
  neighbors_total?: number
}

/** 全图数据 */
export async function getGraph() {
  return request<GraphData>('/graph')
}

/** 节点详情 */
export async function getNodeDetail(elementId: string) {
  return request<NodeDetail>(`/graph/node/${encodeURIComponent(elementId)}`)
}
