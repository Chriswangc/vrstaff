/**
 * GraphView.tsx — 知识图谱可视化（Linear 风格 · 骨架 loading）
 *
 * - 顶部 toolbar 由 App 的 TopBar 提供，这里只做"适配画布/刷新"两个轻操作
 * - Loading 用骨架占位代替 Spin 旋转
 * - 节点颜色：浅色系填充 + 深色文字
 * - 文档节点用粉色矩形 + MENTIONS 边粉色高亮
 * - 侧栏图例可点击 toggle（筛选图谱）
 */

import { useEffect, useRef, useState, useCallback } from 'react'
import { Button, Drawer, Tag, Empty, App as AntApp } from 'antd'
import { ReloadOutlined, AimOutlined } from '@ant-design/icons'
import { Graph } from '@antv/g6'
import { getGraph, getNodeDetail, type GraphData, type NodeDetail } from '../api/graph'
import { cssToken } from './employeesTokens'
// fallback 值的唯一出处 = tokens.gen (tokens.css 的投影), 不再手写第三份 hex
import { tokens } from '../theme/tokens.gen'
import { LABEL_NAMES } from './graphLabels'

/**
 * 节点类型 → 填充色 + 文字色。
 *
 * 值来自 tokens.css 的 --node-* token(暗色档), 经 cssToken 读取。
 * 标签 → token 的对应关系:
 *   Product/PricePlan → product · Feature → feature · ErrorCode → error-code
 *   Policy → policy · Department → department · Restriction/FAQ → faq
 *   Document → document
 */
const NODE_FILL_TOKEN: Record<string, string> = {
  Product: '--node-product',
  PricePlan: '--node-product',
  Feature: '--node-feature',
  ErrorCode: '--node-error-code',
  Policy: '--node-policy',
  Department: '--node-department',
  Restriction: '--node-faq',
  FAQ: '--node-faq',
  Document: '--node-document',
}

const NODE_TEXT_TOKEN: Record<string, string> = {
  Product: '--node-product-text',
  PricePlan: '--node-product-text',
  Feature: '--node-feature-text',
  ErrorCode: '--node-error-code-text',
  Policy: '--node-policy-text',
  Department: '--node-department-text',
  Restriction: '--node-faq-text',
  FAQ: '--node-faq-text',
  Document: '--node-document-text',
}

/** 节点填充色(暗色档; fallback 与 tokens.css 中的值一致, 取自 tokens.gen) */
export const LABEL_COLORS: Record<string, string> = Object.fromEntries(
  Object.entries(NODE_FILL_TOKEN).map(([label, token]) => [
    label,
    cssToken(token, token === '--node-document' ? tokens.nodeDocument : tokens.nodeProduct),
  ])
)

/** 节点文字色 */
export const LABEL_TEXT_COLORS: Record<string, string> = Object.fromEntries(
  Object.entries(NODE_TEXT_TOKEN).map(([label, token]) => [
    label,
    cssToken(token, token === '--node-document-text' ? tokens.nodeDocumentText : tokens.nodeProductText),
  ])
)

// LABEL_NAMES 已拆到 ./graphLabels (见该文件头部注释: 拆它是为了让本组件能被懒加载)

interface GraphViewProps {
  filter?: Set<string>
  onToggleFilter?: (label: string) => void
}

export default function GraphView({ filter: externalFilter, onToggleFilter }: GraphViewProps = {}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const [loading, setLoading] = useState(true)
  const [internalFilter, setInternalFilter] = useState<Set<string>>(new Set(Object.keys(LABEL_COLORS)))
  // 优先用外部传入的 filter（App.tsx 侧栏控制），否则用内部 state
  const filter = externalFilter ?? internalFilter
  const [rawData, setRawData] = useState<GraphData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [detail, setDetail] = useState<NodeDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const { message } = AntApp.useApp()

  /** 渲染图（filter 或数据变化时调用） */
  const renderGraph = useCallback((data: GraphData, currentFilter: Set<string>) => {
    if (!containerRef.current) return

    const filteredNodes = data.nodes.filter((n) => currentFilter.has(n.label))
    const visibleIds = new Set(filteredNodes.map((n) => n.id))
    const filteredEdges = data.edges.filter(
      (e) => visibleIds.has(e.source) && visibleIds.has(e.target)
    )

    if (graphRef.current) {
      graphRef.current.destroy()
      graphRef.current = null
    }

    const graph = new Graph({
      container: containerRef.current,
      autoFit: 'view',
      padding: 40,
      data: {
        nodes: filteredNodes.map((n) => ({
          id: n.id,
          type: n.label === 'Document' ? 'rect' : undefined,
          data: { name: n.name, label: n.label },
        })),
        edges: filteredEdges.map((e, i) => ({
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
          fill: (d: any) => {
            const label = d?.data?.label
            // 暗色是唯一主题: 不再有 isDark 分支
            return LABEL_COLORS[label] || cssToken('--node-document', tokens.nodeDocument)
          },
          stroke: cssToken('--border-default', tokens.borderDefault),
          lineWidth: 1.5,
          labelText: (d: any) => {
            const name: string = d?.data?.name || ''
            return name.length > 10 ? name.slice(0, 10) + '…' : name
          },
          labelPlacement: 'bottom',
          labelFontSize: 11,
          labelFill: cssToken('--text-primary', tokens.textPrimary),
          labelFontWeight: 500,
        },
      },
      edge: {
        style: {
          stroke: (d: any) =>
            d?.data?.type === 'MENTIONS'
              ? cssToken('--node-faq', tokens.nodeFaq)
              : cssToken('--border-subtle', tokens.borderSubtle),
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

  /** 加载数据 */
  const loadGraph = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await getGraph()
      setRawData(data)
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

  /** 切换图例 toggle（点击即过滤） */
  const toggleLabel = (label: string) => {
    if (onToggleFilter) {
      onToggleFilter(label)
      return
    }
    const next = new Set(internalFilter)
    if (next.has(label)) next.delete(label)
    else next.add(label)
    setInternalFilter(next)
    if (rawData) renderGraph(rawData, next)
  }

  return (
    <div style={styles.layout}>
      {/* 工具条：极简、右侧对齐 */}
      <div style={styles.toolbar}>
        <span style={styles.stats}>
          {(rawData?.stats?.node_count ?? 0)} 节点 · {(rawData?.stats?.edge_count ?? 0)} 关系
        </span>
        <div style={{ flex: 1 }} />
        <Button icon={<AimOutlined />} size="small" onClick={() => graphRef.current?.fitView()}>
          适配
        </Button>
        <Button icon={<ReloadOutlined />} size="small" onClick={loadGraph} loading={loading}>
          刷新
        </Button>
      </div>

      {/* 画布 */}
      <div style={styles.canvasWrap}>
        {/* 加载骨架（替代 Spinner 旋转） */}
        {loading && (
          <div style={styles.loadingOverlay}>
            <div className="skeleton" style={{ width: 140, height: 12, borderRadius: 4, marginBottom: 12 }} />
            <div className="skeleton" style={{ width: 220, height: 12, borderRadius: 4, marginBottom: 12 }} />
            <div className="skeleton" style={{ width: 180, height: 12, borderRadius: 4 }} />
          </div>
        )}

        {/* 错误态 */}
        {error && !loading && (
          <div style={styles.center}>
            <Empty description={error} />
          </div>
        )}

        {/* G6 画布 */}
        <div ref={containerRef} style={styles.canvas} />
      </div>

      {/* 节点详情 Drawer */}
      <Drawer
        title={
          detail
            ? `${LABEL_NAMES[detail.label] || detail.label} · ${detail.node?.name || ''}`
            : '节点详情'
        }
        open={!!detail || detailLoading}
        onClose={() => {
          setDetail(null)
          setDetailLoading(false)
        }}
        width={400}
      >
        {detailLoading && (
          <div>
            <div className="skeleton" style={{ width: '60%', height: 12, borderRadius: 4, marginBottom: 10 }} />
            <div className="skeleton" style={{ width: '90%', height: 12, borderRadius: 4, marginBottom: 10 }} />
            <div className="skeleton" style={{ width: '70%', height: 12, borderRadius: 4 }} />
          </div>
        )}
        {detail && (
          <>
            <Tag color={LABEL_TEXT_COLORS[detail.label]?.replace('#', '')}>
              {LABEL_NAMES[detail.label] || detail.label}
            </Tag>
            <div style={{ marginTop: 16 }}>
              {Object.entries(detail.node).map(([k, v]) => (
                <div key={k} style={styles.attrRow}>
                  <span style={styles.attrKey}>{k}</span>
                  <span style={{
                    ...styles.attrVal,
                    display: ['description', 'content', 'answer', 'name'].includes(k) ? 'block' : 'inline',
                  }}>
                    {String(v).length > 300 ? String(v).slice(0, 300) + '…' : String(v)}
                  </span>
                </div>
              ))}
            </div>
            {detail.neighbors.length > 0 && (
              <>
                <h4 style={{ margin: '16px 0 8px', fontSize: 14, fontWeight: 600 }}>
                  关联节点（{detail.neighbors.length}）
                </h4>
                {detail.neighbors.map((nb, i) => (
                  <div key={i} style={styles.neighborRow}>
                    <span style={{
                      width: 10, height: 10, borderRadius: '50%',
                      background: LABEL_COLORS[nb.label] || cssToken('--node-document', tokens.nodeDocument),
                      border: `1px solid ${LABEL_TEXT_COLORS[nb.label] || cssToken('--text-tertiary', tokens.textTertiary)}`,
                      flexShrink: 0,
                    }} />
                    <span style={{ fontWeight: 500 }}>{nb.name}</span>
                    <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', marginLeft: 'auto' }}>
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

const styles: Record<string, React.CSSProperties> = {
  layout: {
    display: 'flex',
    flexDirection: 'column',
    height: '100%',
  },
  toolbar: {
    display: 'flex',
    alignItems: 'center',
    gap: 'var(--space-2)',
    padding: 'var(--space-2) var(--space-4)',
    borderBottom: '1px solid var(--border-default)',
    flexShrink: 0,
  },
  stats: {
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
  },
  canvasWrap: {
    flex: 1,
    position: 'relative',
    background: 'var(--bg-canvas)',
    overflow: 'hidden',
  },
  loadingOverlay: {
    position: 'absolute',
    inset: 0,
    zIndex: 10,
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    // ⚠️ 原值 rgba(255,255,255,0.85) 是**硬编码白色** —— 暗色模式下加载
    //   图谱会先闪一整块白屏, 再变成黑底, 视觉上像闪退。
    //   --bg-glass 亮暗双主题都已正确定义 (亮 rgba(255,255,255,.72) / 暗 rgba(9,9,11,.72))。
    background: 'var(--bg-glass)',
  },
  center: {
    position: 'absolute',
    inset: 0,
    zIndex: 10,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
  },
  canvas: {
    width: '100%',
    height: '100%',
  },
  attrRow: {
    marginBottom: 'var(--space-2)',
    fontSize: 'var(--text-sm)',
  },
  attrKey: {
    color: 'var(--text-tertiary)',
    marginRight: 'var(--space-2)',
    fontSize: 'var(--text-xs)',
  },
  attrVal: {
    color: 'var(--text-primary)',
    wordBreak: 'break-all',
  },
  neighborRow: {
    display: 'flex',
    alignItems: 'center',
    gap: 'var(--space-2)',
    padding: '6px 0',
    fontSize: 'var(--text-sm)',
    borderBottom: '1px solid var(--border-subtle)',
  },
  legend: {
    position: 'absolute',
    top: 16,
    right: 16,
    padding: 'var(--space-3)',
    background: 'var(--bg-canvas)',
    border: '1px solid var(--border-default)',
    borderRadius: 'var(--radius-md)',
    boxShadow: 'var(--shadow-md)',
    zIndex: 1000,
    display: 'flex',
    flexDirection: 'column',
    gap: 4,
    minWidth: 120,
    maxHeight: 'calc(100% - 32px)',
    overflowY: 'auto',
  },
  legendTitle: {
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
    fontWeight: 600,
    marginBottom: 2,
    letterSpacing: 0.3,
  },
  legendItem: {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    padding: '2px 0',
    background: 'transparent',
    border: 'none',
    cursor: 'pointer',
    fontSize: 'var(--text-xs)',
    color: 'var(--text-secondary)',
    textAlign: 'left',
    transition: 'opacity 0.12s ease',
  },
}
