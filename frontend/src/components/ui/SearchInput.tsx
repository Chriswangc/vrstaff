/**
 * ============================================================
 * ui/SearchInput.tsx — 列表检索框 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 23:
 *   宽度 260、可清空、前缀搜索图标。
 *
 * ⭐ 提交时机 = **回车**或**清空** (DocCRM 同款), 不做输入防抖:
 *   打字只更新输入框 (onChange), 回车才发请求 (onSearch) ⇒ 不会每敲一个字
 *   打一次接口; 清空 = 提交空串, 列表回到未检索的状态。
 *
 * ⚠️ placeholder 写清搜什么 (「搜索客户名称」), 它同时是输入框的无障碍名称。
 */

import { Input } from 'antd'
import { SearchOutlined } from '@ant-design/icons'
import { cssVars } from '../../theme/cssVars'

export interface SearchInputProps {
  value: string
  /** 输入框里的文字变化 (尚未提交的检索词)。 */
  onChange: (value: string) => void
  /** 提交检索: 回车 (去首尾空白), 或点清空 (此时是空串)。 */
  onSearch: (value: string) => void
  placeholder?: string
  /** 无障碍名称; 缺省同 placeholder。 */
  ariaLabel?: string
  /** 宽度 (px)。 */
  width?: number
  disabled?: boolean
  autoFocus?: boolean
  /** 输入框的稳定测试标识。 */
  testId?: string
}

export default function SearchInput({
  value,
  onChange,
  onSearch,
  placeholder = '搜索',
  ariaLabel,
  width = 260,
  disabled,
  autoFocus,
  testId,
}: SearchInputProps) {
  return (
    <Input
      className="ui-search"
      style={cssVars({ '--ui-search-width': `${width}px` })}
      allowClear
      disabled={disabled}
      autoFocus={autoFocus}
      data-testid={testId}
      prefix={<SearchOutlined />}
      placeholder={placeholder}
      aria-label={ariaLabel ?? placeholder}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onPressEnter={() => onSearch(value.trim())}
      onClear={() => onSearch('')}
    />
  )
}
