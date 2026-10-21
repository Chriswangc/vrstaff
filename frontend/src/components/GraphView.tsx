/**
 * GraphView.tsx — 知识图谱可视化（Linear 风格 · 骨架 loading）
 *
 * - 顶部 toolbar 由 App 的 TopBar 提供，这里只做"适配画布/刷新"两个轻操作
 * - Loading 用骨架占位代替 Spin 旋转
 * - 节点配色：**白底 + 彩色描边 + 彩色文字**（浅色主题方案）
 *   分类信息由描边色与标签色编码，节点底色不再承载分类 ——
 *   七个标签类同时用彩色底，在白画布上就是一片马赛克，会盖过内容本身。
 * - 侧栏图例可点击 toggle（筛选图谱）
 */

import { useEffect, useRef, useState, useCallback, useMemo } from 'react'
import { Button, Drawer, Empty, App as AntApp } from 'antd'
import { ReloadOutlined, AimOutlined } from '@ant-design/icons'
import { Graph } from '@antv/g6'
import { getGraph, getNodeDetail, type GraphData, type NodeDetail } from '../api/graph'
import { cssToken } from './employeesTokens'
// fallback 值的唯一出处 = tokens.gen (tokens.css 的投影), 不再手写第三份 hex
import { tokens } from '../theme/tokens.gen'
import { LABEL_NAMES } from './graphLabels'
import SemanticTag from './SemanticTag'

/**
 * 节点类型 → 强调色 (描边 + 文字共用一套色)。
 *
 * 值来自 tokens.css 的 --node-*-accent token(浅色档), 经 cssToken 读取。
 * 标签 → token 的对应关系:
 *   Product/PricePlan → product · Feature → feature · ErrorCode → error-code
 *   Policy → policy · Department → department · Restriction/FAQ → faq
 *   Document → document
 */
const NODE_ACCENT_TOKEN: Record<string, string> = {
  Product: '--node-product-accent',
  PricePlan: '--node-product-accent',
  Feature: '--node-feature-accent',
  ErrorCode: '--node-error-code-accent',
  Policy: '--node-policy-accent',
  Department: '--node-department-accent',
  Restriction: '--node-faq-accent',
  FAQ: '--node-faq-accent',
  Document: '--node-document-accent',
}

/** 节点强调色: 描边与文字同色 (同一语义不搞两套色) */
export const LABEL_ACCENT_COLORS: Record<string, string> = Object.fromEntries(
  Object.entries(NODE_ACCENT_TOKEN).map(([label, token]) => [
    label,
    cssToken(token, token === '--node-document-accent' ? tokens.nodeDocumentAccent : tokens.nodeProductAccent),
  ])
)

/** 节点底色: 全部白。未知标签(如 Tool)用次级面兜底, 至少是个可见的圆点。 */
const NODE_FILL = cssToken('--node-fill', tokens.nodeFill)
const NODE_FILL_FALLBACK = cssToken('--node-fill-fallback', tokens.nodeFillFallback)

/** 强调色缺失时的兜底 (中性描边, 不猜彩色) */
const ACCENT_FALLBACK = cssToken('--border-strong', tokens.borderStrong)

// LABEL_NAMES 已拆到 ./graphLabels (见该文件头部注释: 拆它是为了让本组件能被懒加载)

interface GraphViewProps {
  filter?: Set<string>
  onToggleFilter?: (label: string) => void
}

/**
 * 按标签过滤图数据。
 *
 * ⭐ 单独成函数的原因: **渲染与统计必须用同一套口径**。
 *   画布画的是 filteredNodes/filteredEdges, 工具条报的是"多少节点/关系" ——
 *   两处各算一遍, 一旦图例开始起作用, 数字与画面对不上(而且很难发现:
 *   数字看着仍然"正常")。口径只有这一处。
 */
function filterGraphData(
  data: GraphData,
  currentFilter: Set<string>,
): { nodes: GraphData['nodes']; edges: GraphData['edges'] } {
  const nodes = data.nodes.filter((n) => currentFilter.has(n.label))
  const visibleIds = new Set(nodes.map((n) => n.id))
  const edges = data.edges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target))
  return { nodes, edges }
}

export default function GraphView({ filter: externalFilter, onToggleFilter }: GraphViewProps = {}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const [loading, setLoading] = useState(true)
  /**
   * ⭐ 被**隐藏**的标签集合(而不是"显示中的标签集合")。
   *
   * 为什么不是白名单: 图谱里的节点标签**不止图例那 9 种** ——
   * 实测共享 Neo4j 有 222 个节点, 其中 8 个标签是 "Tool"(MCP 工具注册写进去的),
   * 不在 Product/Feature/ErrorCode/Policy/... 这 9 种里。若用"白名单"语义,
   * 这 8 个节点**永远画不出来**(把图例全关再全开也回不来), 而 API 报的
   * node_count 仍然把它们算进去 → 工具条说 222, 画布只画 214, **数字与画面对不上**。
   *
   * 用"黑名单"语义: 默认全显示(数据里有啥就显示啥), 用户点图例才隐藏某一类。
   * 标签集也跟着数据走(图例只列图里真有的类型), 于是"画出来的"永远等于"统计到的"。
   */
  const [hiddenLabels, setHiddenLabels] = useState<Set<string>>(new Set())
  const [rawData, setRawData] = useState<GraphData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [detail, setDetail] = useState<NodeDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const { message } = AntApp.useApp()

  /** 图里实际出现的标签集合(数据驱动, 不写死)。 */
  const dataLabels = useMemo(() => {
    const labels = new Set<string>()
    for (const n of rawData?.nodes ?? []) labels.add(n.label)
    return labels
  }, [rawData])

  /** 生效的过滤集: 外部传入优先; 否则 = 数据里出现的标签 - 用户关掉的。 */
  const filter = useMemo(() => {
    if (externalFilter) return externalFilter
    const next = new Set(dataLabels)
    for (const l of hiddenLabels) next.delete(l)
    return next
  }, [externalFilter, dataLabels, hiddenLabels])

  /**
   * 当前**画出来**的节点/关系数（筛选后）。
   * 与 renderGraph 用的是同一个 filterGraphData —— 口径只有一处，见该函数注释。
   */
  const { visibleNodeCount, visibleEdgeCount } = useMemo(() => {
    if (!rawData) return { visibleNodeCount: 0, visibleEdgeCount: 0 }
    const { nodes, edges } = filterGraphData(rawData, filter)
    return { visibleNodeCount: nodes.length, visibleEdgeCount: edges.length }
  }, [rawData, filter])

  /**
   * 每种标签各有几个节点（图例上标数量）。
   * 没有它, "点了某类图例但数字没变"对用户是谜 —— 真相是那一类本来就没有节点。
   */
  const labelCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const n of rawData?.nodes ?? []) {
      counts.set(n.label, (counts.get(n.label) ?? 0) + 1)
    }
    return counts
  }, [rawData])

  /** 渲染图（filter 或数据变化时调用） */
  const renderGraph = useCallback((data: GraphData, currentFilter: Set<string>) => {
    if (!containerRef.current) return

    const { nodes: filteredNodes, edges: filteredEdges } = filterGraphData(data, currentFilter)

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
          // ⭐ 浅色方案: 白底 + 彩色描边。分类由描边色编码, 底色不再承载分类 ——
          //   七个标签类同时用彩色底, 在白画布上就是一片马赛克。
          fill: (d: any) => {
            const label = d?.data?.label
            return LABEL_ACCENT_COLORS[label] ? NODE_FILL : NODE_FILL_FALLBACK
          },
          stroke: (d: any) => {
            const label = d?.data?.label
            return LABEL_ACCENT_COLORS[label] || ACCENT_FALLBACK
          },
          lineWidth: 1.5,
          labelText: (d: any) => {
            const name: string = d?.data?.name || ''
            return name.length > 10 ? name.slice(0, 10) + '…' : name
          },
          labelPlacement: 'bottom',
          labelFontSize: 11,
          // 标签文字也用分类色 —— 与描边同色, 同一语义不搞两套色
          labelFill: (d: any) => {
            const label = d?.data?.label
            return LABEL_ACCENT_COLORS[label] || cssToken('--text-primary', tokens.textPrimary)
          },
          labelFontWeight: 500,
        },
      },
      edge: {
        style: {
          stroke: (d: any) =>
            d?.data?.type === 'MENTIONS'
              ? cssToken('--node-faq-accent', tokens.nodeFaqAccent)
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

  /**
   * 画图: 数据或过滤集变化时重画。
   * ⭐ 这里**只留这一条**渲染路径 —— 之前是 loadGraph 里直接 renderGraph(data, filter),
   *   图例 toggle 时又手动 renderGraph(rawData, next): 两处调用, 口径容易漂。
   *   现在 filter 由数据派生, 数据或过滤一变这个 effect 就跑, 画布与统计永远同步。
   */
  useEffect(() => {
    if (rawData) renderGraph(rawData, filter)
  }, [rawData, filter, renderGraph])

  /** 切换图例 toggle（点击即过滤/恢复显示） */
  const toggleLabel = (label: string) => {
    if (onToggleFilter) {
      onToggleFilter(label)
      return
    }
    // 只改"隐藏集", 生效的过滤集由它派生 → 画布重画交给上面那个 effect
    setHiddenLabels((prev) => {
      const next = new Set(prev)
      if (next.has(label)) next.delete(label)
      else next.add(label)
      return next
    })
  }

  return (
    <div style={styles.layout}>
      {/* 工具条：极简、右侧对齐 */}
      <div style={styles.toolbar}>
        <span
          style={styles.stats}
          data-testid="graph-stats"
          title={`全量 ${rawData?.stats?.node_count ?? 0} 节点 · ${rawData?.stats?.edge_count ?? 0} 关系`}
        >
          {/* ⭐ 显示的是**当前画出来的**数量, 不是 API 的全量 ——
              图例一能筛选, 全量数字就成了"没有反馈的假数据": 点了图例之后
              画布少了一半, 工具条还写着全量, 用户无从判断筛选是否生效。
              全量放在 title 里, 需要时能查。 */}
          {visibleNodeCount} 节点 · {visibleEdgeCount} 关系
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

        {/* ⭐ 图例 (可点击筛选)
         *
         * ⚠️ 为什么这里补上它: 本文件头注释一直写着"侧栏图例可点击 toggle
         *   (筛选图谱)", styles.legend / legendTitle / legendItem 三个样式
         *   与 toggleLabel() 也都在, 但 **JSX 从未渲染过** —— 于是:
         *     · toggleLabel 是死代码 (git 913d8fe 引入后一次都没被调用)
         *     · 用户按文档预期找不到图例, 也无法按节点类型过滤
         *   文档承诺的功能与实际行为不一致, 这本身就是缺陷。
         *   这里把预留的零件接上, 而不是删掉它们 —— 筛选能力对"节点很多的
         *   图谱"是真需求(一次只看某一类节点), 而且 App.tsx 传的是
         *   <GraphView /> (无 props), 走内部 filter 即可, 不必动 App。
         *
         * 可访问性: 用 button + aria-pressed 表达"该类型当前是否参与显示",
         *   而不是只靠颜色/透明度 —— 颜色区分对读屏用户没有意义。
         */}
        {/* ⚠️ 数据没到之前不渲染图例: 图例上标着"每类有多少节点",
         *   那是数据驱动的 —— 数据没来时显示一个"0 节点"的图例是在骗人。
         *   同理, 图里一个节点都没有时也不显示图例(空壳没有意义)。 */}
        {rawData && dataLabels.size > 0 && (
        <div style={styles.legend} data-testid="graph-legend">
          <div style={styles.legendTitle}>图例 · 点击筛选</div>
          {/* ⭐ 图例条目**跟着数据走**(只列图里真有的标签):
              写死那 9 种标签会漏掉 Tool 这类"别处写进来的"标签 ——
              实测共享图谱 222 个节点里有 8 个 Tool, 它们不在那 9 种里,
              于是永远画不出来, 而接口报的 node_count 仍把它们算进去 →
              工具条数字与画面对不上。数据驱动就没有这个漏。 */}
          {Array.from(dataLabels).map((label) => {
            const on = filter.has(label)
            const count = labelCounts.get(label) ?? 0
            const empty = count === 0
            const name = LABEL_NAMES[label] || label
            return (
              <button
                key={label}
                type="button"
                aria-pressed={on}
                data-testid={`graph-legend-${label}`}
                disabled={empty}
                title={empty ? `${name}: 暂无节点` : on ? `隐藏${name}` : `显示${name}`}
                style={{
                  ...styles.legendItem,
                  opacity: empty ? 0.4 : on ? 1 : 0.35,
                  // 关闭态不能只靠透明度: 文字也要能区分 (色觉障碍)
                  textDecoration: on ? 'none' : 'line-through',
                  cursor: empty ? 'default' : 'pointer',
                }}
                onClick={() => toggleLabel(label)}
              >
                <span
                  style={{
                    width: 10,
                    height: 10,
                    borderRadius: '50%',
                    // 图例色点与画布上的节点**同一套表达**: 白底 + 彩色描边。
                    // 未知标签(不在 LABEL_ACCENT_COLORS 里, 例如写进图谱的 Tool 节点)
                    // 用次级面 + 中性描边兜底 —— 至少是个可见的圆点, 不是透明点。
                    // ⚠️ 想要专属颜色得先加 tokens.css 的 --node-*-accent 再 gen:tokens,
                    //   那是另一件事, 这里不擅自扩色板。
                    background: LABEL_ACCENT_COLORS[label] ? NODE_FILL : NODE_FILL_FALLBACK,
                    border: `1px solid ${LABEL_ACCENT_COLORS[label] || ACCENT_FALLBACK}`,
                    flexShrink: 0,
                  }}
                />
                <span>{name}</span>
                {/* 数量: 让图例本身带信息, 也让"点了没反应"(该类型本就 0 节点)可解释 */}
                <span style={{ marginLeft: 'auto', opacity: 0.65 }}>{count}</span>
              </button>
            )
          })}
        </div>
        )}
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
            {/* ⚠️ 分类标签走 SemanticTag: 把 hex 塞给 antd Tag 的 color prop 会走
               "自定义色"反色逻辑 —— 浅底上就是深底白字, 可读性直接崩掉。 */}
            <SemanticTag tone={LABEL_ACCENT_COLORS[detail.label] || cssToken('--text-tertiary', tokens.textTertiary)}>
              {LABEL_NAMES[detail.label] || detail.label}
            </SemanticTag>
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
                <h4 style={{ margin: '16px 0 8px', fontSize: 'var(--text-md)', fontWeight: 600 }}>
                  关联节点（{detail.neighbors.length}）
                </h4>
                {detail.neighbors.map((nb, i) => (
                  <div key={i} style={styles.neighborRow}>
                    <span style={{
                      width: 10, height: 10, borderRadius: '50%',
                      background: LABEL_ACCENT_COLORS[nb.label] ? NODE_FILL : NODE_FILL_FALLBACK,
                      border: `1px solid ${LABEL_ACCENT_COLORS[nb.label] || ACCENT_FALLBACK}`,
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
    // ⭐ 浅色主题下, 图谱是一张**浮在浅灰画布上的白卡**(工具条 + 画布合成
    //   一张卡: 工具条只有上/左/右边, 画布只有下/左/右边)。
    //   暗色版是全出血的 —— 那时 bg-canvas 与 bg-app 只差一点点, 看不出接缝;
    //   浅色下全出血的白会顶到视口边缘, 失去边界。
    padding: 'var(--space-4)',
    background: 'var(--bg-app)',
    boxSizing: 'border-box',
  },
  toolbar: {
    display: 'flex',
    alignItems: 'center',
    gap: 'var(--space-2)',
    padding: 'var(--space-2) var(--space-4)',
    background: 'var(--bg-canvas)',
    border: '1px solid var(--border-default)',
    borderBottom: 'none',
    borderRadius: 'var(--radius-lg) var(--radius-lg) 0 0',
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
    border: '1px solid var(--border-default)',
    borderRadius: '0 0 var(--radius-lg) var(--radius-lg)',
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
