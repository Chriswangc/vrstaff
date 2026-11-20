/**
 * DagCanvas.tsx — Supervisor 编排 DAG 画布 (页③ 任务编排)
 *
 * ⭐ 渲染真实拓扑 (dagTopology.ts, **22 节点**快照), 节点按类型着色
 *   (七类: 入口出口 / 规划调度 / SubAgent / 数字员工 / HITL / 合规闸 / 答案融合 ——
 *   工具节点在 ActionBus 审计页签, 见 dagTopology.ts 头注释)。
 *
 * 实现: 内联 SVG 分层布局 (无 G6 —— 拓扑是固定 22 节点, 不需要力导向;
 *   手工坐标让"员工七工位"一眼可读)。
 * ⭐ 单主题: 颜色经 cssToken 现读 (canvas 不解析 var())。
 * ⭐ 动效纪律: 只有主链路边有极简流动动画 (stroke-dashoffset), 条件边
 *   静止虚线; reduced-motion 下全部静止。
 *
 * ⭐⭐ 批次 8-G 的三处改动:
 *   1. **主链边换强调色** (`--brand-text`) —— 旧实现主链与条件边都是浅灰,
 *      只差线宽与虚线长度, 实测 `stroke-dasharray` 只有 `6 5` 与 `3 4` 两种,
 *      **一条实线都没有**, 而图例却写着「实线 = 主链路」⇒ 图例在骗人。
 *   2. **图例改用真实的线样本** —— 样本与画布上的边**共用** `EDGE_STYLE`
 *      与同一份颜色 ⇒ 图例**没有可能**再说谎 (不再靠文字断言)。
 *   3. **连线几何交给 `dagGeometry.ts`** —— 回环边走绕行, 不再横穿整张画布;
 *      且"节点缺失"会画成一条可见的异常线, **绝不静默丢边**。
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Button } from 'antd'
import { cssToken } from '../employeesTokens'
import { tokens } from '../../theme/tokens.gen'
import {
  DAG_NODES,
  DAG_EDGES,
  DAG_LEGEND,
  DAG_VIEWBOX,
  DAG_NODE_H,
  DAG_NODE_W,
  type DagNodeType,
} from './dagTopology'
import { EDGE_STYLE, computeEdgeGeometry } from './dagGeometry'
import { cssVars } from '../../theme/cssVars'

/** 节点类型 → token 名 (描边 + 文字; 底色统一 node-fill)。 */
const TYPE_TOKEN: Record<DagNodeType, string> = {
  entry: '--text-tertiary',
  planner: '--brand-text',
  agent: '--accent-cyan',
  employee: '--agent-accent',
  hitl: '--warning',
  gate: '--risk-review-text',
  fusion: '--success',
}

function tokenOr(name: string, fallback: string): string {
  return cssToken(name, fallback)
}

const FALLBACK: Record<DagNodeType, string> = {
  entry: tokens.textTertiary,
  planner: tokens.brandText,
  agent: tokens.accentCyan,
  employee: tokens.agentAccent,
  hitl: tokens.warning,
  gate: tokens.riskReviewText,
  fusion: tokens.success,
}

/**
 * ⭐⭐ 2026-11-19 批次 UX-v4 (设计 P1-6): 画布**首次渲染就 fitView**,
 *   并给一枚「适应画布」按钮。
 *
 * 此前的问题 (设计实测): 画布固定用 `viewBox="0 0 1400 620"`, 而 SVG 元素
 * 铺满容器 ⇒ 容器宽高比与拓扑宽高比不一致时, `preserveAspectRatio=meet`
 * 会留出**上下两条空白带** ⇒ 节点群只占画布 ~66% 面积, 而画布其余部分是空的。
 *
 * ⇒ 现在: 量出**节点群的外接矩形**, 按容器尺寸算缩放, 让 SVG 元素**正好**
 *   等于节点群 (含 24px 余量) ⇒ 节点群占画布 ≈ 100% (口径: 节点群外接矩形
 *   / SVG 元素外接矩形, 验收 ≥ 75%)。
 *   · 容器尺寸变化 (窗口缩放 / 侧栏折叠) ⇒ 自动重算 (ResizeObserver);
 *   · 「适应画布」按钮 ⇒ 手动重算 (拓扑或容器变了都能一键回位)。
 *
 * ⚠️ 只动**渲染层**: DOM 结构、边的几何、图例都不变 (R-15 同款纪律)。
 */
interface FitState {
  /** SVG 的 viewBox (拓扑坐标系) */
  vb: string
  /** SVG 元素的像素宽高 (0 = 还没量到, 用 CSS 兜底) */
  w: number
  h: number
}

/** 节点群的外接矩形 (拓扑坐标系)。 */
const NODE_BOX = (() => {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const n of DAG_NODES) {
    minX = Math.min(minX, n.x)
    minY = Math.min(minY, n.y)
    maxX = Math.max(maxX, n.x + DAG_NODE_W)
    maxY = Math.max(maxY, n.y + DAG_NODE_H)
  }
  return { x: minX, y: minY, w: maxX - minX, h: maxY - minY }
})()

/** 节点群四周留的余量 (拓扑单位) */
const FIT_PADDING = 24

/** 画布的最小宽度 (px) —— 窄屏下宁可横向滚动, 也不把 22 个节点压成一团 */
const MIN_CANVAS_W = 1000

export default function DagCanvas() {
  const colors = useMemo(() => {
    const byType = Object.fromEntries(
      (Object.keys(TYPE_TOKEN) as DagNodeType[]).map((t) => [
        t,
        tokenOr(TYPE_TOKEN[t], FALLBACK[t]),
      ])
    ) as Record<DagNodeType, string>
    return {
      byType,
      nodeFill: tokenOr('--node-fill', tokens.nodeFill),
      track: tokenOr('--rail-track', tokens.railTrack),
      // ⭐ 主链用**强调色** (深板岩), 条件边用浅灰轨道色 ——
      //   两者亮度差足够大, 不必依赖"线宽差 0.6"才能分辨。
      edgeMain: tokenOr('--brand-text', tokens.brandText),
      edgeConditional: tokenOr('--rail-track', tokens.railTrack),
      edgeUnresolved: tokenOr('--risk-review-text', tokens.riskReviewText),
      label: tokenOr('--text-primary', tokens.textPrimary),
    }
  }, [])

  const geometry = useMemo(() => computeEdgeGeometry(DAG_NODES, DAG_EDGES), [])

  // ============================================================
  // ⭐⭐ P1-6: fitView —— 首次渲染 + 容器尺寸变化 + 手动按钮
  // ============================================================
  const wrapRef = useRef<HTMLDivElement>(null)
  const [fit, setFit] = useState<FitState>({
    vb: `0 0 ${DAG_VIEWBOX.width} ${DAG_VIEWBOX.height}`,
    w: 0,
    h: 0,
  })

  const computeFit = useCallback(() => {
    const el = wrapRef.current
    if (!el) return
    const rect = el.getBoundingClientRect()
    // ⚠️ 量不到 (容器还没布局 / 宽度为 0) ⇒ 保持现状, 不写 0 进去
    if (rect.width < 80 || rect.height < 80) return
    const boxW = NODE_BOX.w + FIT_PADDING * 2
    const boxH = NODE_BOX.h + FIT_PADDING * 2
    // ⚠️ 宽度下限 1000px: 窄屏下容器只有 ~343px, 若按容器宽算, 22 个节点
    //   会被压成一团看不清 ⇒ 宁可让画布**横向滚动** (容器 overflow:auto),
    //   也要保住节点的可读性 (与旧样式的 min-width: 1000px 同款取舍)。
    // ⚠️ 只缩不放: 放大到 1 以上会把节点放大到失真 (SVG 文字跟着放大)
    const scale = Math.min(
      1,
      Math.max(rect.width, MIN_CANVAS_W) / boxW,
      rect.height / boxH,
    )
    setFit({
      vb: `${NODE_BOX.x - FIT_PADDING} ${NODE_BOX.y - FIT_PADDING} ${boxW} ${boxH}`,
      w: Math.round(boxW * scale),
      h: Math.round(boxH * scale),
    })
  }, [])

  // ⭐ 首次渲染就 fit (useLayoutEffect: 量得到尺寸, 不闪一帧旧布局)
  useLayoutEffect(() => {
    computeFit()
  }, [computeFit])

  // ⭐ 容器尺寸变了 (窗口缩放 / 左栏折叠) ⇒ 自动重算
  useEffect(() => {
    const el = wrapRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => computeFit())
    ro.observe(el)
    return () => ro.disconnect()
  }, [computeFit])

  return (
    <div
      data-testid="dag-canvas"
      className="dag-block dag-block--d-flex-fd-col-h-full-mh-0-p-space-4-bg-bg-canvas-thoctv"
    >
      {/* 图例: 类型着色契约 (守卫断言 legend 七类齐全) */}
      <div
        data-testid="dag-legend"
        className="dag-block-ai dag-block-ai--d-flex-ai-center-g-14-fw2-wrap-pb-10-fs2-0"
      >
        {DAG_LEGEND.map((l) => (
          <span key={l.type} className="dag-row dag-row--d-inline-flex-ai-center-g-6-fs-xs-c-secondary">
            <span
              data-testid={`dag-legend-${l.type}`}
              className="dag-box dag-box--w-10-h-10-br-3-bg-node-fill-fs2-0 fe-border"
              style={cssVars({ '--fe-border': `2px solid ${colors.byType[l.type]}` })}
            />
            {l.label}
          </span>
        ))}
        {/*
          ⭐ 边的图例用**真实的线样本**, 不靠文字断言 ——
            样本与画布上的边共用 EDGE_STYLE 与同一份颜色常量,
            所以"图例说的"与"图上画的"在**结构上**不可能漂移。
            (8-G 真缺陷 G-2: 旧图例写「实线 = 主链路」, 而图上一条实线都没有。)
        */}
        <span
          data-testid="dag-legend-edges"
          className="dag-box-fs dag-box-fs--fs-xs-c-muted-ml-auto"
        >
          <svg
            data-testid="dag-legend-sample-main"
            width="30"
            height="6"
            className="dag-legend-sample"
            aria-hidden="true"
          >
            <line
              data-testid="dag-legend-line-main"
              x1="0"
              y1="3"
              x2="30"
              y2="3"
              stroke={colors.edgeMain}
              strokeWidth={EDGE_STYLE.main.strokeWidth}
              strokeDasharray={EDGE_STYLE.main.dasharray}
              className="dag-edge-flow"
            />
          </svg>
          <span data-testid="dag-legend-label-main">主链路</span>
          <svg
            data-testid="dag-legend-sample-conditional"
            width="30"
            height="6"
            className="dag-legend-sample"
            aria-hidden="true"
          >
            <line
              data-testid="dag-legend-line-conditional"
              x1="0"
              y1="3"
              x2="30"
              y2="3"
              stroke={colors.edgeConditional}
              strokeWidth={EDGE_STYLE.conditional.strokeWidth}
              strokeDasharray={EDGE_STYLE.conditional.dasharray}
            />
          </svg>
          <span data-testid="dag-legend-label-conditional">条件边</span>
          · 工具调用经 ActionBus 收口 → 见「审计流水」页签
        </span>
        {/* ⭐⭐ P1-6: 「适应画布」按钮 —— 拓扑/容器变了都能一键回位。
            ⭐ 它是**控件**, 不是页头 (F-08-b 红线: 不得新增横贯页头条) ——
            它住在图例这一行里, 与图例同属"画布自己的工具"。 */}
        <Button
          size="small"
          onClick={computeFit}
          data-testid="dag-fit-view"
          className="dag-box-fs dag-box-fs--fs-xs-c-muted"
        >
          适应画布
        </Button>
      </div>

      <div ref={wrapRef} className="dag-block-fx dag-block-fx--fx-1-mh-0-ov-auto dag-block-fit">
        <svg
          data-testid="dag-topology-svg"
          viewBox={fit.vb}
          /* ⭐ 尺寸走 CSS 变量: 量出来的值是**运行时**的, 写不进样式层
             (knowledge.css 的纪律: "算不出来的动态值留内联") ⇒ 用变量传。
             ⚠️ 还没量到时**不下发变量** ⇒ CSS 兜底值生效 (不会闪一个 0×0)。 */
          style={
            fit.w > 0
              ? ({ '--dag-fit-w': `${fit.w}px`, '--dag-fit-h': `${fit.h}px` } as React.CSSProperties)
              : undefined
          }
          className="dag-block-w dag-block-w--fit"
          role="img"
          aria-label="Supervisor 编排拓扑图"
        >
          {/*
            边: 条件边静止虚线; 主链路边带极简流动动画 (reduced-motion 静止)。
            ⭐ 走 `<path>` 而不是 `<line>` —— 回环边需要折线绕行。
            ⭐ 每条边都有 testid ⇒ 守卫能指名道姓地问"这条边画出来了吗",
              而不是只能数元素个数 (旧实现的 `edgeLine()` 返回 null 时
              那条边会**无声消失**)。
          */}
          {geometry.map((g, i) => {
            const style = g.main ? EDGE_STYLE.main : EDGE_STYLE.conditional
            const unresolved = g.kind === 'unresolved'
            return (
              <path
                key={`${g.from}-${g.to}-${i}`}
                data-testid={g.testId}
                data-edge-kind={g.kind}
                data-edge-from={g.from}
                data-edge-to={g.to}
                d={g.path}
                fill="none"
                stroke={
                  unresolved
                    ? colors.edgeUnresolved
                    : g.main
                      ? colors.edgeMain
                      : colors.edgeConditional
                }
                strokeWidth={style.strokeWidth}
                strokeDasharray={style.dasharray}
                className={!unresolved && g.main && style.animated ? 'dag-edge-flow' : undefined}
                opacity={unresolved ? 1 : g.main ? 0.95 : 0.7}
              />
            )
          })}

          {/* 节点: 面板底色 + 类型描边 + 类型色文字 (与知识图谱同一表达语言) */}
          {DAG_NODES.map((n) => (
            <g key={n.id} data-testid={`dag-node-${n.id}`} data-node-type={n.type}>
              <rect
                x={n.x}
                y={n.y}
                width={DAG_NODE_W}
                height={DAG_NODE_H}
                rx={6}
                fill={colors.nodeFill}
                stroke={colors.byType[n.type]}
                strokeWidth={1.4}
              />
              <text
                x={n.x + DAG_NODE_W / 2}
                y={n.y + DAG_NODE_H / 2 + 4}
                textAnchor="middle"
                fontSize={11.5}
                fontWeight={500}
                fill={colors.byType[n.type]}
                className="dag-block-us dag-block-us--us-none"
              >
                {n.label}
              </text>
            </g>
          ))}
        </svg>
      </div>
    </div>
  )
}
