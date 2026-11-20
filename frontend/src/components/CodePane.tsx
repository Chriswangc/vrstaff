/**
 * CodePane — 深色代码/日志区块 (brief 组件规范)
 *
 * Trace 链路 / 审计流水 / Shell 输出 / 守卫报表的统一载体:
 *   深底 (双主题恒暗, --code-* token) + JetBrains Mono + 行号列。
 * ⚠️ 深底在浅色模式下也是深的 —— 这是 brief 的明文规定
 *   ("代码/日志区块：深色代码块"), 不是主题没跟上。
 */
import type { CSSProperties, ReactNode } from 'react'
import { cssVars } from '../theme/cssVars'

export default function CodePane({
  title,
  extra,
  lines,
  children,
  maxHeight = 320,
  style,
  className,
}: {
  /** 左上角标题 (如 "TRACE · run_8f3a") */
  title?: ReactNode
  /** 标题行右侧 (如时间范围 / 刷新按钮) */
  extra?: ReactNode
  /** 日志行 (每行一个 <div>; 传 lines 时忽略 children) */
  lines?: ReactNode[]
  /** 自定义内容 (无 lines 时) */
  children?: ReactNode
  maxHeight?: number
  style?: CSSProperties
  /** ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-a): 外部样式类 —— 让"这个面板多高"
   *  这类**声明**住在样式层, 而不是靠调用方写内联样式。 */
  className?: string
}) {
  // ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-a): max-height 的**声明**住在样式层
  //   (.fe-code-max-h), 这里只把"这次要多高"这个**值**送进去。
  const merged = { ...style, ...cssVars({ '--fe-max-height': maxHeight }) }
  return (
    <div
      data-testid="code-pane"
      className={`code-block code-block--d-flex-fd-col-mh-0-bg-code-bg-bd-1px-solid-var-c-1djqe5${className ? ` ${className}` : ''}`}
      style={merged}
    >
      {(title || extra) && (
        <div
          className="code-block-ai code-block-ai--d-flex-ai-center-g-space-2-p-6px-12px-bdb-1px-so-z1x52e"
        >
          <span className="code-text code-text--ff-font-mono-fw-500">{title}</span>
          {extra && <span className="code-block-ml code-block-ml--ml-auto-d-inline-flex-g-8-ai-center">{extra}</span>}
        </div>
      )}
      <div
        className="code-block-m code-block-m--m-0-p-10px-12px-ov-auto-ff-font-mono-fs-12-lh-1d-ihjg7p fe-code-max-h"
      >
        {lines
          ? lines.map((l, i) => (
              <div key={i} className="code-row code-row--d-flex-g-10">
                <span className="code-box code-box--op-0d4-us-none-mw-28-ta-right">
                  {i + 1}
                </span>
                <span className="code-box-ws code-box-ws--ws-pre-wrap-mw-0">{l}</span>
              </div>
            ))
          : children}
      </div>
    </div>
  )
}
