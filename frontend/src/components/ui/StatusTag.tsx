/**
 * ============================================================
 * ui/StatusTag.tsx — 状态标签 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13:
 *   浅底标签: 圆角 5、12px、字重 500; 色档 = 文字档 token + 同色浅底
 *   (文字在自己的浅底上 ≥ 4.5:1, tokenContrast 守卫钉着)。
 *
 * ⭐ 色档用 data-tone 而不是修饰符类名 —— 全仓禁止 `--` 修饰符类名
 *   (uxv7ClassNameGuard), 变体一律走 data 属性。
 *
 * ⚠️ 状态码 → 色档的规则在 ./statusTone.ts (单一出处), 页面不要自己写三元表达式。
 *   风险档 / 意图 / 任务状态仍走 theme/semantic.ts 的 SemanticTag, 两者不混用。
 */

import type { ReactNode } from 'react'
import type { StatusTone } from './statusTone'

export type { StatusTone }

export interface StatusTagProps {
  /** 色档; 缺省 default (中性灰)。 */
  tone?: StatusTone
  children: ReactNode
  className?: string
  /** 悬停说明 (比如状态的完整含义)。 */
  title?: string
}

export default function StatusTag({ tone = 'default', children, className, title }: StatusTagProps) {
  return (
    <span
      className={className ? `ui-status ${className}` : 'ui-status'}
      data-tone={tone}
      data-testid="ui-status-tag"
      title={title}
    >
      {children}
    </span>
  )
}
