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

import { useMemo } from 'react'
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
              className="dag-box dag-box--w-10-h-10-br-3-bg-node-fill-fs2-0"
              style={{ border: `2px solid ${colors.byType[l.type]}` }}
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
      </div>

      <div className="dag-block-fx dag-block-fx--fx-1-mh-0-ov-auto">
        <svg
          data-testid="dag-topology-svg"
          viewBox={`0 0 ${DAG_VIEWBOX.width} ${DAG_VIEWBOX.height}`}
          className="dag-block-w dag-block-w--w-full-mw-1000-h-full-d-block"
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
