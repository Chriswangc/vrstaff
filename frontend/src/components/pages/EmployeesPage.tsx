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
import MigrationNotice from '../MigrationNotice'
import { useWorkforceStore } from '../../stores/workforce'

export default function EmployeesPage() {
  // ⭐ 切片 1：**迁移态**（决策 71 的停用闸门）——
  //   名册在切片 1 被停用（503 + 迁移标记）⇒ 这不是「名册还没有员工」，
  //   也不是「取不到」⇒ 整块画布换成一句「功能升级中」。
  const migration = useWorkforceStore((s) => s.migration)

  if (migration) {
    return (
      <div className="employees-page">
        <div className="emppage-block-p">
          <MigrationNotice info={migration} />
        </div>
      </div>
    )
  }

  return (
    <div className="employees-page">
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
 * ⭐⭐ 2026-11-19 批次 UX-v4 (设计 P1-10): GraphBackdrop **改造** —— 去掉连线。
 *
 * 此前它画的是一批**节点 + 连线**的「知识图谱暗纹」, 而连线会从**卡片的缝隙**
 * 里露出来 ⇒ 卡片之间横着一截一截的短线 (设计实测: "卡片缝隙里出现半截连线")
 * ⇒ 读起来像"画坏了的图", 而不是纹理。
 *
 * ⇒ 现在只留**极淡的圆点阵** (固定的确定性点位, 无随机):
 *   · 点是**纹理**, 不是"图" ⇒ 不会再被读成连接关系;
 *   · 缝隙里看到的是均匀的点, 没有任何"断掉的线";
 *   · 组件名与 testid 保留 (装饰层, 不是功能层), 便于日后决定整体去留。
 */
function GraphBackdrop() {
  const nodes: [number, number][] = [
    [4, 12], [14, 6], [26, 14], [38, 8], [50, 16], [62, 7], [74, 13], [86, 6], [95, 15],
    [9, 26], [21, 30], [35, 25], [48, 29], [60, 24], [73, 28], [88, 24],
    [6, 42], [18, 38], [31, 43], [44, 38], [57, 42], [70, 38], [83, 42], [93, 37],
    [12, 54], [27, 52], [41, 56], [55, 51], [68, 55], [81, 51],
  ]
  return (
    <svg
      aria-hidden="true"
      data-testid="overview-graph-backdrop"
      className="employees-page-graph-backdrop"
      viewBox="0 0 100 60"
      preserveAspectRatio="xMidYMid slice"
    >
      {nodes.map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r={i % 5 === 0 ? 0.45 : 0.3} fill="var(--border-default)" />
      ))}
    </svg>
  )
}
