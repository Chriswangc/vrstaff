/**
 * ============================================================
 * OntologyGraph.tsx — 本体语义图 / 数据图 (G6 v5)
 * ============================================================
 *
 * ⭐ 作用: 把 AO 的两张图 (语义图 / 数据图) 画成一张 sci-fi 风格的画布。
 *   · 「语义图」= 术语之间的关系 (术语 ↔ 术语)
 *   · 「数据图」= 表 / 列之间的关系
 *
 * ⭐⭐ 为什么**颜色走 token 而不是现读 CSS var**:
 *   G6 画在 canvas 上 ⇒ `fillStyle` **不解析 var()** (这是硬约束, 不是疏忽)。
 *   ⇒ 色值走 `cssToken('--token', tokens.xxx)` —— 运行时读 computed style,
 *     token 仍是**唯一真相源** (tokens.css 改了, 图跟着改, 不会静默漂)。
 *
 * ⭐ 为什么辉光在 **CSS** 里而不在 G6 的 style 里:
 *   G6 v5 的 `BaseStyleProps` 没有 `shadow*` 属性 ⇒ 想画辉光只能走 CSS
 *   (画布容器的环 + 网格底 + 扫描线)。见 styles/ontology.css。
 *
 * ⚠️ 「取不到」与「没有」必须分开 (fetchState 纪律):
 *   图取不到 ⇒ 明说「取不到」; 图里**真的**没有节点 ⇒ 才是「没有节点」。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Graph } from '@antv/g6'
import {
  getDataGraph,
  getSemanticGraph,
  type OntologyGraphEnvelope,
  type OntologyGraphLink,
  type OntologyGraphNode,
} from '../api/ontology'
import { cssToken } from './employeesTokens'
import { tokens } from '../theme/tokens.gen'
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'

export type OntologyGraphMode = 'semantic' | 'data'

export interface OntologyGraphProps {
  /** 画哪张图。 */
  mode: OntologyGraphMode
  /** 点节点时的回调 (上层据此开详情抽屉)。 */
  onSelect?: (nodeId: string) => void
}

/** 图里节点的 id (AO 的节点 id 字段可能是 `id`, 也可能是 `name`)。 */
function nodeIdOf(node: OntologyGraphNode): string {
  return node.id ?? node.name ?? ''
}

/** 节点的显示名。 */
function nodeLabelOf(node: OntologyGraphNode): string {
  const raw = node.name ?? node.id ?? ''
  return raw.length > 12 ? `${raw.slice(0, 12)}…` : raw
}

/**
 * ⭐ 边的两端 id —— AO 的边用 `source` / `target`, 但可能带节点对象。
 *   解析不出来 ⇒ 返回空串 (那条边画不出来, 不该硬凑)。
 */
function edgeEnds(link: OntologyGraphLink): { source: string; target: string } {
  const rawSource = link.source
  const rawTarget = link.target
  const source =
    typeof rawSource === 'string'
      ? rawSource
      : (rawSource as { id?: string } | undefined)?.id ?? ''
  const target =
    typeof rawTarget === 'string'
      ? rawTarget
      : (rawTarget as { id?: string } | undefined)?.id ?? ''
  return { source, target }
}

export default function OntologyGraph({ mode, onSelect }: OntologyGraphProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<any>(null)
  const [nodes, setNodes] = useState<OntologyGraphNode[]>([])
  const [links, setLinks] = useState<OntologyGraphLink[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  /**
   * ⭐ 画布色板 —— 运行时现读 computed style (canvas 不解析 var())。
   *   单主题 ⇒ 色板不会变 ⇒ memo 依赖恒为 []。
   */
  const colors = useMemo(
    () => ({
      accent: cssToken('--ontology-accent', tokens.ontologyAccent),
      nodeFill: cssToken('--ontology-node-fill', tokens.ontologyNodeFill),
      nodeFillAlt: cssToken('--ontology-node-fill-alt', tokens.ontologyNodeFillAlt),
      edge: cssToken('--ontology-edge', tokens.ontologyEdge),
      label: cssToken('--text-primary', tokens.textPrimary),
    }),
    [],
  )

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const envelope: OntologyGraphEnvelope =
        mode === 'semantic' ? await getSemanticGraph() : await getDataGraph()
      const payload = envelope?.data ?? { nodes: [], links: [] }
      setNodes(Array.isArray(payload.nodes) ? payload.nodes : [])
      setLinks(Array.isArray(payload.links) ? payload.links : [])
    } catch (e: any) {
      setError(e?.message ?? '本体图谱取不到')
      // ⚠️ 失败时**清空** ⇒ 画布上不会留着上一份数据 (那会把"取不到"演成"没有")
      setNodes([])
      setLinks([])
    } finally {
      setLoading(false)
    }
  }, [mode])

  useEffect(() => {
    void load()
  }, [load])

  /** 重画: 数据或模式一变就重画 (口径只有这一处)。 */
  useEffect(() => {
    if (!containerRef.current) return
    if (graphRef.current) {
      graphRef.current.destroy()
      graphRef.current = null
    }

    const graph = new Graph({
      container: containerRef.current,
      autoFit: 'view',
      padding: 40,
      data: {
        nodes: nodes.map((n) => ({
          id: nodeIdOf(n),
          data: { name: nodeLabelOf(n), label: n.label ?? n.type ?? '' },
        })),
        edges: links
          .map((l, i) => {
            const { source, target } = edgeEnds(l)
            return { id: `oe_${i}`, source, target, data: { type: l.type ?? '' } }
          })
          // ⭐ 端点对不上的边画不出来 ⇒ 直接剔掉 (画一条指向虚空的线更糟)
          .filter((e) => e.source !== '' && e.target !== ''),
      },
      node: {
        style: {
          size: 18,
          radius: 9,
          // ⭐ 白底 + 彩色描边: 画布底色已经是浅色 ⇒ 节点底色不再承载分类
          fill: (d: any) => (d?.data?.label ? colors.nodeFillAlt : colors.nodeFill),
          stroke: colors.accent,
          lineWidth: 1.5,
          labelText: (d: any) => d?.data?.name ?? '',
          labelPlacement: 'bottom',
          labelFontSize: 11,
          labelFill: colors.label,
          labelFontWeight: 500,
        },
      },
      edge: {
        style: {
          stroke: colors.edge,
          strokeWidth: 1,
          endArrow: true,
          endArrowSize: 5,
        },
      },
      layout: {
        type: 'd3-force',
        manyBody: { strength: -180 },
        link: { distance: 100 },
      },
      behaviors: ['zoom-canvas', 'drag-canvas', 'drag-element'],
    })

    graph.on('node:click', (evt: any) => {
      const id = evt?.target?.id || evt?.itemId
      if (id) onSelect?.(String(id))
    })

    graph.render()
    graphRef.current = graph
  }, [nodes, links, colors, onSelect])

  useEffect(
    () => () => {
      if (graphRef.current) {
        graphRef.current.destroy()
        graphRef.current = null
      }
    },
    [],
  )

  // ⭐ 失败信号接进共享判定 (error 必须在最前 ⇒ 不能被 loading / 空态盖住)
  const phase = fetchPhase({ loading, error, count: nodes.length })

  return (
    <div className="ontology-graph">
      <div className="ontology-graph-toolbar">
        <span className="ontology-graph-stats" data-testid="ontology-graph-stats">
          {nodes.length} 节点 · {links.length} 关系
        </span>
        <span className="ontology-graph-mode">{mode === 'semantic' ? '语义图' : '数据图'}</span>
      </div>

      {phase === 'error' ? (
        <FetchNotice phase={phase} error={error} onRetry={() => void load()} />
      ) : null}

      {phase === 'empty' ? (
        <FetchNotice phase={phase} emptyText="这张图里还没有节点。" />
      ) : null}

      {/* ⭐ 画布**始终**在 DOM 里 (G6 需要一个真实容器); 失败/空态时它只是空的 */}
      <div
        ref={containerRef}
        className="ontology-graph-canvas"
        data-testid="ontology-graph-canvas"
        aria-hidden={phase === 'error' || phase === 'empty'}
      />
    </div>
  )
}
