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
  stats?: { node_count?: number; edge_count?: number }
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
}

/** 全图数据 */
export async function getGraph() {
  return request<GraphData>('/graph')
}

/** 节点详情 */
export async function getNodeDetail(elementId: string) {
  return request<NodeDetail>(`/graph/node/${encodeURIComponent(elementId)}`)
}
