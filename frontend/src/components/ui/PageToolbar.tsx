/**
 * ============================================================
 * ui/PageToolbar.tsx — 列表工具栏 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23:
 *   筛选在左 (SearchInput + 下拉), 操作在右; 坐在卡片面板 (ui-panel) 的顶部,
 *   底下一条发丝边把它和表格分开。
 *
 * ⚠️ 主按钮不放这里 —— 「新建 X」放页头的 actions, 工具栏只放筛选、
 *    「共 N 条」和批量操作 (DocCRM 同款)。
 */

import type { ReactNode } from 'react'

export interface PageToolbarProps {
  /** 左侧: 筛选控件。 */
  filters?: ReactNode
  /** 右侧: 计数、批量操作、次按钮。 */
  actions?: ReactNode
  /** 无障碍名称; 缺省「筛选与操作」。 */
  label?: string
  className?: string
}

export default function PageToolbar({ filters, actions, label, className }: PageToolbarProps) {
  return (
    <div
      className={className ? `ui-toolbar ${className}` : 'ui-toolbar'}
      role="region"
      aria-label={label ?? '筛选与操作'}
      data-testid="ui-toolbar"
    >
      <div className="ui-toolbar__filters">{filters}</div>
      {actions ? <div className="ui-toolbar__actions">{actions}</div> : null}
    </div>
  )
}
