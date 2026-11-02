/**
 * ============================================================
 * GraphDrawer.tsx — 知识图谱抽屉 (70vw 宽)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC §3.4)。
 *
 * ⭐ 为什么是 70vw 而不是窄抽屉:
 *   G6 画布是**重可视化** —— 节点按类型着色、连线有流向、图例可切换。
 *   塞进 480px 的窄抽屉, 节点会挤成一团, 那不是"图谱", 是一堆看不清的圆点。
 *   ⇒ 图谱单独占一个宽抽屉, 而**不是**对话页底部的常驻面板。
 *
 * ⭐ 图谱本体仍是既有 GraphView 组件 (含统计条 / 图例 / 节点详情二级抽屉),
 *   这里只负责把它放进抽屉 —— 不重写第二份图谱实现。
 */

import { lazy, Suspense } from 'react'
import { Spin } from 'antd'

const GraphView = lazy(() => import('./GraphView'))

export default function GraphDrawer() {
  return (
    <Suspense
      fallback={
        <div className="gdrawer-block gdrawer-block--d-flex-jc-center-pt-80">
          <Spin />
        </div>
      }
    >
      <GraphView />
    </Suspense>
  )
}
