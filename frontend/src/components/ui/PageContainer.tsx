/**
 * ============================================================
 * ui/PageContainer.tsx / Panel — 页面容器与卡片面板 (页面模板原语)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23:
 *   PageContainer: 页面最外层 —— 留白走 --page-padding (≤1350 / ≤900 自动降档),
 *     内容居中限宽, 子块之间统一 20px 间距。
 *   Panel: 卡片面板 —— 一整块白底 + 发丝边 + 16 圆角; 列表页把
 *     「工具栏 + 表格 + 分页」放在同一个 Panel 里 (工具栏的发丝边把它和表格分开)。
 *
 * ⚠️ 页头 (AppPageHeader) 不放进 Panel —— 它直接坐在页面上 (DocCRM 同款)。
 */

import type { ReactNode } from 'react'

export interface PageContainerProps {
  children: ReactNode
  className?: string
}

export default function PageContainer({ children, className }: PageContainerProps) {
  return (
    <div className={className ? `ui-page ${className}` : 'ui-page'} data-testid="ui-page">
      {children}
    </div>
  )
}

export interface PanelProps {
  children: ReactNode
  className?: string
}

/** 卡片面板 (列表页: 工具栏 + 表格 + 分页)。 */
export function Panel({ children, className }: PanelProps) {
  return (
    <div className={className ? `ui-panel ${className}` : 'ui-panel'} data-testid="ui-panel">
      {children}
    </div>
  )
}
