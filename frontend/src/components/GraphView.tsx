/**
 * GraphView.tsx — 知识图谱可视化（G6 v5 力导向图 + 节点类型筛选）
 *
 * 两类节点:
 *   知识节点（8 种领域类型，圆形）+ 导入文档节点（Document，粉色矩形）
 * 三种视图: 全部 / 纯知识图谱（隐藏文档）/ 导入文档（文档 + 其关联邻域）
 */

import { useEffect, useRef, useState, useCallback } from 'react'
import { Button, Drawer, Spin, Tag, Empty, App as AntApp, Segmented } from 'antd'
import { ReloadOutlined, FullscreenOutlined } from '@ant-design/icons'
import { Graph } from '@antv/g6'
import { getGraph, getNodeDetail, type GraphData, type NodeDetail } from '../api/graph'

/** 节点类型 → 颜色（v2: 浅色系填充，去高饱和） */
export const LABEL_COLORS: Record<string, string> = {
  Product: '#dbeafe',     // 内部系统 (浅蓝)
  Feature: '#d1fae5',     // 功能模块 (浅绿)
  ErrorCode: '#fee2e2',   // 错误码 (浅红)
  Policy: '#e2e8f0',      // 运维制度 (浅灰)
  Department: '#fef3c7',  // 技术团队 (浅黄)
  Restriction: '#cffafe', // 系统限制 (浅青)
  FAQ: '#ede9fe',         // 常见问题 (浅紫)
  PricePlan: '#f1f5f9',   // SLA 等级 (极浅灰)
  Document: '#fce7f3',    // 导入文档 (浅粉)
}

export const LABEL_NAMES: Record<string, string> = {
  Product: '内部系统',
  Feature: '功能模块',
  ErrorCode: '错误码',
  Policy: '运维制度',
  Department: '技术团队',
  Restriction: '系统限制',
  FAQ: '常见问题',
  PricePlan: 'SLA 等级',
  Document: '导入文档',
}

type GraphFilter = 'all' | 'knowledge' | 'documents'

const FILTER_OPTIONS = [
  { label: '全部', value: 'all' },
  { label: '知识图谱', value: 'knowledge' },
  { label: '导入文档', value: 'documents' },
]

/** 按筛选条件过滤全图数据（纯前端过滤，无需后端支持） */
function filterGraphData(data: GraphData, filter: GraphFilter): GraphData {
  if (filter === 'all') return data

  if (filter === 'knowledge') {
    // 纯知识图谱: 隐藏 Document 节点及其连边
    const visibleIds = new Set(
      data.nodes.filter((n) => n.label !== 'Document').map((n) => n.id)
    )
    return {
      nodes: data.nodes.filter((n) => visibleIds.has(n.id)),
      edges: data.edges.filter(
        (e) => visibleIds.has(e.source) && visibleIds.has(e.target)
      ),
      stats: data.stats,
    }
  }

  // documents: Document 节点 + 其一跳邻居（MENTIONS 连接的实体）
  const docIds = new Set(
    data.nodes.filter((n) => n.label === 'Document').map((n) => n.id)
  )
  const neighborIds = new Set<string>()
  const docEdges: GraphData['edges'] = []

  for (const e of data.edges) {
    if (docIds.has(e.source) || docIds.has(e.target)) {
      docEdges.push(e)
      neighborIds.add(e.source)
      neighborIds.add(e.target)
    }
  }
  const visibleIds = new Set([...docIds, ...neighborIds])

  return {
    nodes: data.nodes.filter((n) => visibleIds.has(n.id)),
    edges: data.edges.filter(
      (e) => visibleIds.has(e.source) && visibleIds.has(e.target)
    ),
    stats: data.stats,
  }
}

export default function GraphView() {
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState<GraphFilter>('all')
  const [rawData, setRawData] = useState<GraphData | null>(null)
  const [stats, setStats] = useState({ node_count: 0, edge_count: 0 })
  const [error, setError] = useState<string | null>(null)
  const [detail, setDetail] = useState<NodeDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const { message } = AntApp.useApp()

  /** 渲染/重渲染图（filter 或数据变化时调用） */
  const renderGraph = useCallback((data: GraphData, currentFilter: GraphFilter) => {
    if (!containerRef.current) return

    const filtered = filterGraphData(data, currentFilter)

    if (graphRef.current) {
      graphRef.current.destroy()
      graphRef.current = null
    }

    const graph = new Graph({
      container: containerRef.current,
      autoFit: 'view',
      padding: 40,
      data: {
        nodes: filtered.nodes.map((n) => ({
          id: n.id,
          type: n.label === 'Document' ? 'rect' : undefined, // 文档节点用矩形区分
          data: { name: n.name, label: n.label },
        })),
        edges: filtered.edges.map((e, i) => ({
          id: `e_${i}`,
          source: e.source,
          target: e.target,
          data: { type: e.type },
        })),
      },
      node: {
        style: {
          size: (d: any) => (d?.data?.label === 'Document' ? [46, 26] : 22),
          radius: (d: any) => (d?.data?.label === 'Document' ? 6 : 11),
          fill: (d: any) => LABEL_COLORS[d?.data?.label] || '#94a3b8',
          stroke: '#fff',
          lineWidth: 1.5,
          labelText: (d: any) => {
            const name: string = d?.data?.name || ''
            return name.length > 10 ? name.slice(0, 10) + '…' : name
          },
          labelPlacement: 'bottom',
          labelFontSize: 11,
          labelFill: '#1A1B1C',
        },
      },
      edge: {
        style: {
          stroke: '#D9D9D9',
          strokeWidth: 1,
          endArrow: true,
          endArrowSize: 5,
        },
      },
      layout: {
        type: 'd3-force',
        manyBody: { strength: -160 },
        link: { distance: 90 },
      },
      behaviors: ['zoom-canvas', 'drag-canvas', 'drag-element'],
    })

    graph.on('node:click', async (evt: any) => {
      const id = evt?.target?.id || evt?.itemId
      if (!id) return
      setDetailLoading(true)
      setDetail(null)
      try {
        const d = await getNodeDetail(id)
        setDetail(d)
      } catch (e: any) {
        message.error(e.message)
      } finally {
        setDetailLoading(false)
      }
    })

    graph.render()
    graphRef.current = graph
  }, [])

  /** 拉取全图数据 */
  const loadGraph = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await getGraph()
      setRawData(data)
      setStats(data.stats)
      renderGraph(data, filter)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [filter, renderGraph])

  useEffect(() => {
    loadGraph()
    return () => {
      if (graphRef.current) {
        graphRef.current.destroy()
        graphRef.current = null
      }
    }
  }, [])

  /** 筛选切换 → 用已缓存数据重渲染（不发请求） */
  const handleFilterChange = (value: GraphFilter) => {
    setFilter(value)
    if (rawData) renderGraph(rawData, value)
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* 工具栏 */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 12,
        padding: '12px 20px', background: '#fff',
        borderBottom: '1px solid #e2e8f0', flexShrink: 0,
      }}>
        <h2 style={{ fontSize: 16, margin: 0 }}>知识图谱</h2>
        <Segmented options={FILTER_OPTIONS} value={filter}
          onChange={(v) => handleFilterChange(v as GraphFilter)} />
        <span style={{ fontSize: 12, color: '#94a3b8' }}>
          {stats.node_count} 节点 · {stats.edge_count} 关系
        </span>
        <div style={{ flex: 1 }} />
        <Button icon={<FullscreenOutlined />} size="small"
          onClick={() => graphRef.current?.fitView()}>
          适配画布
        </Button>
        <Button icon={<ReloadOutlined />} size="small"
          onClick={loadGraph} loading={loading}>
          刷新
        </Button>
      </div>

      {/* 画布 */}
      <div style={{ flex: 1, position: 'relative', background: '#f8fafc' }}>
        {loading && (
          <div style={{
            position: 'absolute', inset: 0, zIndex: 10,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            background: 'rgba(255,255,255,0.8)',
          }}>
            <div style={{ color: 'var(--color-text-secondary)', fontSize: 'var(--font-size-caption)' }}>加载中…</div>
          </div>
        )}
        {error && !loading && (
          <div style={{
            position: 'absolute', inset: 0, zIndex: 10,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
          }}>
            <Empty description={error} />
          </div>
        )}
        <div ref={containerRef} style={{ width: '100%', height: '100%' }} />
      </div>

      {/* 节点详情 Drawer */}
      <Drawer
        title={detail ? `${LABEL_NAMES[detail.label] || detail.label} · ${detail.node?.name || ''}` : '节点详情'}
        open={!!detail || detailLoading}
        onClose={() => { setDetail(null); setDetailLoading(false) }}
        width={380}
      >
        {detailLoading && <Spin style={{ display: 'block', margin: '40px auto' }} />}
        {detail && (
          <>
            <Tag color={LABEL_COLORS[detail.label]?.replace('#', '')}>
              {LABEL_NAMES[detail.label] || detail.label}
            </Tag>
            <div style={{ marginTop: 16 }}>
              {Object.entries(detail.node).map(([k, v]) => (
                <div key={k} style={{ marginBottom: 8, fontSize: 13 }}>
                  <span style={{ color: '#94a3b8', marginRight: 8 }}>{k}:</span>
                  <span style={{
                    color: 'var(--color-text)',
                    wordBreak: 'break-all',
                    display: k === 'description' || k === 'content' || k === 'answer' ? 'block' : 'inline',
                  }}>
                    {String(v).length > 300 ? String(v).slice(0, 300) + '...' : String(v)}
                  </span>
                </div>
              ))}
            </div>
            {detail.neighbors.length > 0 && (
              <>
                <h4 style={{ margin: '16px 0 8px' }}>关联节点（{detail.neighbors.length}）</h4>
                {detail.neighbors.map((nb, i) => (
                  <div key={i} style={{
                    display: 'flex', alignItems: 'center', gap: 8,
                    padding: '6px 0', fontSize: 13,
                    borderBottom: '1px solid #f1f5f9',
                  }}>
                    <span style={{
                      width: 10, height: 10, borderRadius: '50%',
                      background: LABEL_COLORS[nb.label] || '#94a3b8',
                      flexShrink: 0,
                    }} />
                    <span style={{ fontWeight: 500 }}>{nb.name}</span>
                    <span style={{ color: '#94a3b8', fontSize: 11, marginLeft: 'auto' }}>
                      {nb.direction === 'out' ? '→' : '←'} {nb.relation}
                    </span>
                  </div>
                ))}
              </>
            )}
          </>
        )}
      </Drawer>
    </div>
  )
}