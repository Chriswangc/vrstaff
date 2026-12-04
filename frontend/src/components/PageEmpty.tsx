/**
 * ============================================================
 * PageEmpty.tsx — 页面/面板两级「真空态」（2026-11-07 批次 F1 空态归一）
 * ============================================================
 *
 * ⭐ 与 FetchNotice 的分工:
 *   FetchNotice 管「取不到」（失败/降级 —— 那是 fetch 状态机的事）;
 *   本组件管「确实没有」（数据为空 —— 结构性的空）。
 *   两者混用会把一次数据库故障演成"什么都没有"（与办公室 unknown ≠ idle
 *   同一条纪律: 两种状态在界面上必须可区分）。
 *
 * ⭐ 为什么收成组件: 此前各视图的 Empty padding 至少 5 种规格
 *   （80px 24px / 48px 24px / 32px 0 / 0 / 居中撑满），Empty 图片
 *   默认大图与 SIMPLE 混用无规则可循 —— 空态是"统一呈现"的最后一环,
 *   它自己先得统一。
 *
 * 两档（刻度内取值）:
 *   page  = 画布级空态（默认大图 + 48px 上下留白）
 *   panel = 抽屉/面板内空态（SIMPLE 小图 + 32px 上下留白）
 *
 * ⭐ 只给**上下**留白, 水平留白归宿主容器（office-page / workspace 页签 /
 *   抽屉 body / obs·orch 容器都自带水平 padding; 唯一裸宿主——名册空态——
 *   由调用方包进 .roster-box-p 页面容器）。再嵌一层水平 padding 就是
 *   56-64px 双层留白, 且空态与填充态左缘不同轴（审查发现的原缺陷）。
 *
 * 样式住 tokens.css（全局基础样式层 —— 与 .skeleton/.stagger-in 同层,
 * 本组件被 employees/office/workforce 多个视图共用, 不属于任何单一视图）。
 */

import type { ReactNode } from 'react'
import { Empty } from 'antd'

export default function PageEmpty({
  description,
  size = 'page',
}: {
  description: ReactNode
  size?: 'page' | 'panel'
}) {
  const cls = size === 'panel' ? 'page-empty page-empty--panel' : 'page-empty page-empty--page'
  return (
    <div className={cls}>
      <Empty
        image={size === 'panel' ? Empty.PRESENTED_IMAGE_SIMPLE : Empty.PRESENTED_IMAGE_DEFAULT}
        description={<span className="page-empty-text">{description}</span>}
      />
    </div>
  )
}
