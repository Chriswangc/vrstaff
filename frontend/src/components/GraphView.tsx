/**
 * GraphView.tsx — 知识图谱可视化（Linear 风格 · 骨架 loading）
 *
 * - ⚠️ 2026-10-29 双模块 IA 重塑: 知识图谱不再是"页面级 toolbar + 整块画布",
 *   而是**右抽屉**承载 (70vw 宽) ⇒ 这里的 toolbar 属于抽屉内容, 由 GraphDrawer 渲染。
 *   本组件只做"适配画布/刷新"两个轻操作。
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
import { buildGraphStatsTitle } from './graphStatsTitle'
// ⭐ 批次 8-U: 关联节点的标题文案是纯函数, 单独成模块(不拖 G6 进单测)。
import { buildNeighborTotalText } from './graphNeighborTitle'
import SemanticTag from './SemanticTag'
import { useDrawerEscape } from '../hooks/useDrawerEscape'

/**
 * 节点类型 → 强调色 token (描边 + 文字共用一套色)。
 *
 * 值来自 tokens.css 的 --node-*-accent token(两档), 经 cssToken 读取。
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

/**
 * ⭐ canvas 读不到 CSS var —— 所以色值在组件内**现读** computed style,
 *   而不是抄成模块级常量 (抄了就是第二份真相源, tokens.css 一改就静默漂移)。
 *   单主题 (2026-10-29) ⇒ 色板不会变 ⇒ useMemo 依赖恒为 []。
 */
export interface GraphColors {
  /** 节点强调色: 描边与文字同色 (同一语义不搞两套色) */
  labels: Record<string, string>
  /** 节点底色: 面板底色档。未知标签(如 Tool)用次级面兜底。 */
  nodeFill: string
  nodeFillFallback: string
  /** 强调色缺失时的兜底 (中性描边, 不猜彩色) */
  accentFallback: string
}

export function resolveGraphColors(): GraphColors {
  return {
    labels: Object.fromEntries(
      Object.entries(NODE_ACCENT_TOKEN).map(([label, token]) => [
        label,
        cssToken(
          token,
          token === '--node-document-accent' ? tokens.nodeDocumentAccent : tokens.nodeProductAccent
        ),
      ])
    ),
    nodeFill: cssToken('--node-fill', tokens.nodeFill),
    nodeFillFallback: cssToken('--node-fill-fallback', tokens.nodeFillFallback),
    accentFallback: cssToken('--border-strong', tokens.borderStrong),
  }
}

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

  // ⭐⭐⭐ 8-W: ESC 兜底 —— 节点详情抽屉用了 `autoFocus={false}`,
  //   焦点不在面板里 ⇒ rc-drawer 自己的 ESC 处理器收不到按键
  //   ⇒ 必须由本 hook 在 document 上兜, 否则 ESC 关不掉这个抽屉。
  const closeDetailDrawer = useCallback(() => {
    setDetail(null)
    setDetailLoading(false)
  }, [])
  useDrawerEscape(!!detail || detailLoading, closeDetailDrawer)

  // ⭐ canvas 读不到 CSS var, 所以色值在组件内现读 computed style。
  //   单主题 (2026-10-29) ⇒ 色板不会变 ⇒ memo 依赖恒为 []。
  const colors = useMemo(() => resolveGraphColors(), [])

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
   * ⭐⭐ 关联节点的**标题文案** (2026-10-31 批次 8-U)。
   *
   *   · `neighbors_total` = 权限过滤后的**真实条数**(后端下发, 不限 50);
   *   · `neighbors`       = 只取**前 50 条**的列表。
   *   ⇒ 两者不等时必须**说清楚**「只显示前 N 条」——
   *     否则「关联节点（50）」会被读成"一共就 50 个"(8-U 实测的假话)。
   *   ⇒ 后端没下发总数时**退回显示条数**(不假装知道总数)。
   */
  const neighborTotalText = useMemo(
    () =>
      buildNeighborTotalText({
        shown: detail?.neighbors.length ?? 0,
        total: detail?.neighbors_total,
      }),
    [detail],
  )

  /**
   * 工具条 tooltip 里的**总数**文案 (2026-10-30 批次 8-N, G-19)。
   * 实现与理由见 graphStatsTitle.ts —— 单独成模块是为了让单测不必拖进 G6。
   */
  const statsTitle = useMemo(() => buildGraphStatsTitle(rawData?.stats), [rawData])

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

  /** 渲染图（filter / 数据 / 主题变化时调用） */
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
          // ⭐ 面板底色 + 彩色描边。分类由描边色编码, 底色不再承载分类 ——
          //   七个标签类同时用彩色底, 在画布上就是一片马赛克。
          fill: (d: any) => {
            const label = d?.data?.label
            return colors.labels[label] ? colors.nodeFill : colors.nodeFillFallback
          },
          stroke: (d: any) => {
            const label = d?.data?.label
            return colors.labels[label] || colors.accentFallback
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
            return colors.labels[label] || cssToken('--text-primary', tokens.textPrimary)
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
  }, [colors])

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
          title={statsTitle}
        >
          {/* ⭐ 显示的是**当前画出来的**数量, 不是 API 的全量 ——
              图例一能筛选, 全量数字就成了"没有反馈的假数据": 点了图例之后
              画布少了一半, 工具条还写着全量, 用户无从判断筛选是否生效。
              全量放在 title 里, 需要时能查。 */}
          {visibleNodeCount} 节点 · {visibleEdgeCount} 关系
        </span>
        <div className="graph-row graph-row--fx-1" />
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
            <div className="skeleton skeleton--w-140-h-12-br-4-mb-12" />
            <div className="skeleton skeleton--w-220-h-12-br-4-mb-12" />
            <div className="skeleton skeleton--w-180-h-12-br-4" />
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
                  className="graph-box graph-box--w-10-h-10-br-50pct-fs2-0" style={{ background: colors.labels[label] ? colors.nodeFill : colors.nodeFillFallback, border: `1px solid ${colors.labels[label] || colors.accentFallback}` }}
                />
                <span>{name}</span>
                {/* 数量: 让图例本身带信息, 也让"点了没反应"(该类型本就 0 节点)可解释 */}
                <span className="graph-box-ml graph-box-ml--ml-auto-op-0d65">{count}</span>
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
        onClose={closeDetailDrawer}
        // ⭐⭐⭐ 8-W: 响应式宽度 —— 窄屏上 400px 固定宽会把抽屉推出视口。
        //   与 stores/drawer.ts 的 DRAWER_WIDTHS 同一套写法 (min + 100vw)。
        width="min(400px, 100vw)"
        /**
         * ⭐⭐⭐ 8-W: **非模态** —— 与全局抽屉 AppDrawer 同一条规则。
         *
         * 这一层是**嵌套**抽屉(它渲染在 AppDrawer 的 graph 档内容里),
         * 而 antd Drawer 默认带全屏遮罩 ⇒ 点开节点的瞬间, 一层遮罩
         * **同时锁死左栏与图谱画布**, 连画布本身都点不动。
         * ⇒ mask={false}: 遮罩不挡路, 图谱画布仍可点。
         *
         * ⚠️ 已知边界(本批**不做**, 如实登记):
         *   这里仍是**第二个抽屉外壳**(嵌套)。仓库约定是"外壳归 AppDrawer",
         *   但节点详情是**图谱抽屉的二级面板** —— 把它收进全局 store 会
         *   **顶掉图谱抽屉本身**(全局抽屉只有一个 kind)。
         *   要彻底消掉它得把它改成图谱抽屉内的内联面板(UI 改造, 且该路径
         *   当前**零 e2e 覆盖**)⇒ 本批只修"看得见的症状"(遮罩 + 宽度),
         *   结构那一层留到有浏览器级覆盖时再做。
         */
        mask={false}
        /**
         * ⭐⭐ 8-W: **不抢焦点** —— 与 AppDrawer 同一条规则。
         *   非模态面板不该把用户的位置拽走。规则由 drawerFamily 守卫统一守。
         *
         * ⚠️⚠️ 代价: 因为不抢焦点, rc-drawer 的 ESC 处理器(挂在面板上)收不到按键
         *   ⇒ 必须由 `useDrawerEscape` 在 document 层兜住 (见下面那行 hook 调用)。
         */
        autoFocus={false}
      >
        {detailLoading && (
          <div>
            <div className="skeleton skeleton--w-60pct-h-12-br-4-mb-10" />
            <div className="skeleton skeleton--w-90pct-h-12-br-4-mb-10" />
            <div className="skeleton skeleton--w-70pct-h-12-br-4" />
          </div>
        )}
        {detail && (
          <>
            {/* ⚠️ 分类标签走 SemanticTag: 把 hex 塞给 antd Tag 的 color prop 会走
               "自定义色"反色逻辑 —— 浅底上就是深底白字, 可读性直接崩掉。 */}
            <SemanticTag tone={colors.labels[detail.label] || cssToken('--text-tertiary', tokens.textTertiary)}>
              {LABEL_NAMES[detail.label] || detail.label}
            </SemanticTag>
            <div className="graph-box-mt graph-box-mt--mt-16">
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
                <h4 className="graph-box-m graph-box-m--m-16px-0-8px-fs-text-md-fw-600">
                  {/* ⭐⭐ 2026-10-31 批次 8-U: 括号里的数是**权限过滤后的真实总数**
                      (后端 neighbors_total), 不是"当前显示了几条"。
                      列表只取前 50 条 ⇒ 被截断时必须说清楚"只显示前 N 条" ——
                      否则「关联节点（50）」会被读成"一共就 50 个"。 */}
                  关联节点（{neighborTotalText}）
                </h4>
                {detail.neighbors.map((nb, i) => (
                  <div key={i} style={styles.neighborRow}>
                    <span className="graph-box graph-box--w-10-h-10-br-50pct-fs2-0" style={{ background: colors.labels[nb.label] ? colors.nodeFill : colors.nodeFillFallback, border: `1px solid ${colors.labels[nb.label] || colors.accentFallback}` }} />
                    <span className="graph-text graph-text--fw-500">{nb.name}</span>
                    <span className="graph-box-c graph-box-c--c-muted-fs-xs-ml-auto">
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
    // 2026-11-07: 1000 与 antd Drawer 同值, 靠 DOM 顺序裁决 —— 收敛到 20:
    // 容器内仍压住 G6 画布与 loading 层(10), 又绝不与任何抽屉平级。
    zIndex: 20,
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
