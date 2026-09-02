/**
 * GraphView.tsx — 知识图谱可视化（AntV G6 v5 力导向图）
 *
 * 节点颜色按 9 种类型区分，点击节点展示属性 + 邻居 Drawer
 */

import { useEffect, useRef, useState, useCallback } from 'react'
import { Button, Drawer, Spin, Tag, Empty, App as AntApp } from 'antd'
import { ReloadOutlined, FullscreenOutlined } from '@ant-design/icons'
import { Graph } from '@antv/g6'
import { getGraph, getNodeDetail, type GraphData, type NodeDetail } from '../api/graph'

/** 节点类型 → 颜色（与后端 schema 对应，Document 粉色突出导入内容；App 侧栏图例共用） */
export const LABEL_COLORS: Record<string, string> = {
  Product: '#2563eb',     // 内部系统
  Feature: '#059669',     // 功能模块
  ErrorCode: '#dc2626',   // 错误码
  Policy: '#475569',      // 运维制度
  Department: '#d97706',  // 技术团队
  Restriction: '#0891b2', // 系统限制
  FAQ: '#7c3aed',         // 常见问题
  PricePlan: '#64748b',   // SLA 等级
  Document: '#db2777',    // 导入文档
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

export default function GraphView() {
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const [loading, setLoading] = useState(true)
  const [stats, setStats] = useState({ node_count: 0, edge_count: 0 })
  const [error, setError] = useState<string | null>(null)
  const [detail, setDetail] = useState<NodeDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const { message } = AntApp.useApp()

  const loadGraph = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data: GraphData = await getGraph()
      setStats(data.stats)

      if (graphRef.current) {
        graphRef.current.destroy()
        graphRef.current = null
      }
      if (!containerRef.current) return

      const graph = new Graph({
        container: containerRef.current,
        autoFit: 'view',
        padding: 40,
        data: {
          nodes: data.nodes.map((n) => ({
            id: n.id,
            data: { name: n.name, label: n.label },
          })),
          edges: data.edges.map((e, i) => ({
            id: `e_${i}`,
            source: e.source,
            target: e.target,
            data: { type: e.type },
          })),
        },
        node: {
          style: {
            size: (d: any) => (d?.data?.label === 'Document' ? 34 : 22),
            fill: (d: any) => LABEL_COLORS[d?.data?.label] || '#94a3b8',
            stroke: '#fff',
            lineWidth: 2,
            labelText: (d: any) => {
              const name: string = d?.data?.name || ''
              return name.length > 10 ? name.slice(0, 10) + '…' : name
            },
            labelPlacement: 'bottom',
            labelFontSize: 11,
            labelFill: '#334155',
          },
        },
        edge: {
          style: {
            stroke: '#cbd5e1',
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

      await graph.render()
      graphRef.current = graph
    } catch (e: any) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadGraph()
    return () => {
      if (graphRef.current) {
        graphRef.current.destroy()
        graphRef.current = null
      }
    }
  }, [])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* 工具栏 */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: 12,
        padding: '12px 20px', background: '#fff',
        borderBottom: '1px solid #e2e8f0', flexShrink: 0,
      }}>
        <h2 style={{ fontSize: 16, margin: 0 }}>知识图谱</h2>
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
            background: 'rgba(248,250,252,0.8)',
          }}>
            <Spin tip="加载图谱数据..." />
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
                    color: '#1e293b',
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