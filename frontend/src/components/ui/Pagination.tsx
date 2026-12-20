/**
 * ============================================================
 * ui/Pagination.tsx — 列表分页 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13:
 *   每页 20 / 50 / 100, 默认 20, 显示「共 N 条」。
 *
 * ⚠️ 与 hooks/useTableQuery.ts 配套: 默认每页条数是同一个出处 (DEFAULT_PAGE_SIZE)。
 *    只给一个可选项时不显示切换器 (固定每页条数的列表)。
 */

import { Pagination as AntPagination } from 'antd'
import { DEFAULT_PAGE_SIZE } from '../../hooks/useTableQuery'

export const PAGE_SIZE_OPTIONS = [20, 50, 100] as const

export interface PaginationProps {
  page: number
  pageSize: number
  total: number
  /** 翻页或换每页条数。 */
  onChange: (page: number, pageSize: number) => void
  disabled?: boolean
  /** 可选的每页条数; 缺省 20 / 50 / 100。 */
  pageSizeOptions?: readonly number[]
  className?: string
}

export default function Pagination({
  page,
  pageSize,
  total,
  onChange,
  disabled,
  pageSizeOptions = PAGE_SIZE_OPTIONS,
  className,
}: PaginationProps) {
  const sizes = pageSizeOptions.length > 0 ? [...pageSizeOptions] : [pageSize || DEFAULT_PAGE_SIZE]
  return (
    <div
      className={className ? `ui-pagination ${className}` : 'ui-pagination'}
      data-testid="ui-pagination"
    >
      <AntPagination
        current={page}
        pageSize={pageSize}
        total={total}
        disabled={disabled}
        showSizeChanger={sizes.length > 1}
        pageSizeOptions={sizes.map(String)}
        onChange={(nextPage, nextSize) => onChange(nextPage, nextSize)}
        showTotal={(count) => `共 ${count} 条`}
      />
    </div>
  )
}
