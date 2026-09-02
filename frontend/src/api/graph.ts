/**
 * api/graph.ts — 知识图谱可视化 API 封装
 */

const BASE_URL = '/api/graph'

export interface GraphNode {
  id: string
  name: string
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
  stats: { node_count: number; edge_count: number }
}

export interface NodeDetail {
  node: Record<string, any>
  label: string
  neighbors: {
    name: string
    label: string
    relation: string
    direction: 'out' | 'in'
  }[]
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `请求失败 (${res.status})`)
  }
  return res.json()
}

/** 获取全图数据 */
export async function getGraph(): Promise<GraphData> {
  return handle(await fetch(BASE_URL))
}

/** 获取节点详情 + 邻居 */
export async function getNodeDetail(elementId: string): Promise<NodeDetail> {
  return handle(await fetch(`${BASE_URL}/node/${encodeURIComponent(elementId)}`))
}