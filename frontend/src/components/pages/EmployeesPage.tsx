/**
 * ============================================================
 * EmployeesPage.tsx — 全部员工 (名册卡阵)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑: 原来这是「总览页」(演示档控制面板 + 名册卡阵),
 * 现在控制面板搬进了「全局配置」抽屉 (检索 concern 不该长在员工页上),
 * 剩下的名册卡阵独立成页 —— 左栏「工位」组末项「全部员工」进入。
 *
 * ⭐ 名册回答"有谁", 办公室回答"此刻" —— 两者互补, 不是重复。
 */

import EmployeesRoster from '../EmployeesRoster'

export default function EmployeesPage() {
  return (
    <div className="emppage-block emppage-block--pos-rel-h-full-ov-auto">
      {/* 极淡知识图谱暗纹 (装饰, 不交互) */}
      <GraphBackdrop />
      {/* F1: 这层只当 GraphBackdrop 的定位容器 —— 留白/限宽归 .roster-box-p
          (此前两层各带 padding ⇒ 名册水平留白 44px) */}
      <div className="emppage-block-p">
        <EmployeesRoster />
      </div>
    </div>
  )
}

/**
 * 知识图谱暗纹背景: 固定一批确定性节点/连线 (无随机 —— 每次渲染一致),
 * 描边走 border token, 透明度 0.5 ⇒ 隐约可见。
 */
function GraphBackdrop() {
  const nodes: [number, number][] = [
    [4, 12], [14, 6], [26, 14], [38, 8], [50, 16], [62, 7], [74, 13], [86, 6], [95, 15],
    [9, 26], [21, 30], [35, 25], [48, 29], [60, 24], [73, 28], [88, 24],
    [6, 42], [18, 38], [31, 43], [44, 38], [57, 42], [70, 38], [83, 42], [93, 37],
    [12, 54], [27, 52], [41, 56], [55, 51], [68, 55], [81, 51],
  ]
  const edges: [number, number][] = [
    [0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 8],
    [0, 9], [2, 10], [4, 11], [6, 12], [8, 13], [10, 14], [12, 15],
    [9, 16], [11, 17], [13, 18], [15, 19], [17, 20], [19, 21], [14, 22], [21, 23],
    [16, 24], [18, 25], [20, 26], [22, 27], [24, 25], [26, 27], [25, 28], [27, 29],
  ]
  return (
    <svg
      aria-hidden="true"
      data-testid="overview-graph-backdrop"
      className="emppage-block-pos emppage-block-pos--pos-abs-inset-0-w-full-h-full-pe-none-op-0d5"
      viewBox="0 0 100 60"
      preserveAspectRatio="xMidYMid slice"
    >
      {edges.map(([a, b], i) => (
        <line
          key={i}
          x1={nodes[a][0]}
          y1={nodes[a][1]}
          x2={nodes[b][0]}
          y2={nodes[b][1]}
          stroke="var(--border-subtle)"
          strokeWidth="0.12"
        />
      ))}
      {nodes.map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r={i % 5 === 0 ? 0.45 : 0.3} fill="var(--border-default)" />
      ))}
    </svg>
  )
}
