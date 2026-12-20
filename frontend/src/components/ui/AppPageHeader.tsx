/**
 * ============================================================
 * ui/AppPageHeader.tsx — 页头 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23、31:
 *   标题 + 说明在左, 操作在右; **不做面包屑**。
 *   直接坐在页面上, 不包卡片 —— 卡片只包「工具栏 + 表格」那一整块 (ui-panel)。
 *   ≤768px 竖排: 操作靠左、占满一行。
 *
 * ⚠️ 页面标题是 h1 —— 一个页面只放一个 AppPageHeader。
 * ⚠️ 主按钮放 actions 的**最后** (最右); 「刷新」这类次按钮排在它前面。
 */

import type { ReactNode } from 'react'

export interface AppPageHeaderProps {
  /** 页面标题 (h1)。 */
  title: ReactNode
  /** 一句话说明 (次要文字)。 */
  description?: ReactNode
  /** 右侧操作。 */
  actions?: ReactNode
  className?: string
}

export default function AppPageHeader({
  title,
  description,
  actions,
  className,
}: AppPageHeaderProps) {
  return (
    <header className={className ? `ui-page-header ${className}` : 'ui-page-header'} data-testid="ui-page-header">
      <div className="ui-page-header__main">
        <h1 className="ui-page-header__title">{title}</h1>
        {description ? <p className="ui-page-header__description">{description}</p> : null}
      </div>
      {actions ? <div className="ui-page-header__actions">{actions}</div> : null}
    </header>
  )
}
