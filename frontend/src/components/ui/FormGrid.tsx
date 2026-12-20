/**
 * ============================================================
 * ui/FormGrid.tsx — 表单栅格 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13:
 *   弹窗里的表单默认两列 (标签在上), 备注这类长字段用 <FormGridWide> 占满整行;
 *   ≤900px 收成一列。
 *
 * ⚠️ 只管排版: 字段本身仍用 antd <Form.Item>, 校验规则跟着字段走。
 */

import type { ReactNode } from 'react'

export interface FormGridProps {
  children: ReactNode
  /** 列数, 默认 2。 */
  columns?: 1 | 2
  className?: string
}

export default function FormGrid({ children, columns = 2, className }: FormGridProps) {
  return (
    <div
      className={className ? `ui-form-grid ${className}` : 'ui-form-grid'}
      data-columns={columns}
      data-testid="ui-form-grid"
    >
      {children}
    </div>
  )
}

/** 占满整行的字段 (备注 / 附件)。必须放在 <FormGrid> 里。 */
export function FormGridWide({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={className ? `ui-form-grid__wide ${className}` : 'ui-form-grid__wide'}>
      {children}
    </div>
  )
}
