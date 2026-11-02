/**
 * ============================================================
 * FetchNotice.tsx — 「取不到」与「没有」的统一呈现 (批次 8-T)
 * ============================================================
 *
 * ⭐ 它是 `fetchState.ts::fetchPhase()` 的**唯一**渲染出口:
 *   判据说一处 (fetchState.ts), 呈现说一处 (本文件) ——
 *   ⇒ 一条规则两个真相源, 不是三个。
 *
 * ⭐ 为什么 **loading 不在这里画**:
 *   每个消费点本来就有自己的加载表现 (antd Table 的 loading 遮罩、
 *   骨架屏、Spin)。本组件再画一个 ⇒ 两个转圈叠在一起。
 *   ⇒ 本组件只管**失败**与**空**; loading 阶段返回 null。
 *   (判定仍然会返回 'loading' —— 消费点需要的话可以自己分支。)
 *
 * ⚠️ `data-testid` / `data-phase` 是守卫的锚点:
 *   守卫断言的是**效果** —— "失败时界面上有「取不到」, 且**没有**「还没有…」",
 *   而不是"源码里出现了某个字符串"。
 */

import { Button, Spin } from 'antd'
import type { ReactNode } from 'react'
import { FETCH_NOTICE, type FetchPhase } from './fetchState'

export interface FetchNoticeProps {
  /** 由 fetchPhase() 判定出来的相位 */
  phase: FetchPhase
  /** 失败详情 (请求错误原文)。有它才显示, 免得出现空白的错误框。 */
  error?: string | null
  /** 空态正文 (phase === 'empty' 时用)。可以是任意节点, 例如 antd 的 <Empty>。 */
  emptyText?: ReactNode
  /** 空态的补充 (例如行动指引)。失败态**不**给行动指引 —— 取不到 ≠ 没有。 */
  emptyExtra?: ReactNode
  /** 失败态的「重试」按钮。 */
  onRetry?: () => void
  /** 紧凑模式: 表格内 / 小区块。 */
  compact?: boolean
}

export default function FetchNotice({
  phase,
  error,
  emptyText,
  emptyExtra,
  onRetry,
  compact,
}: FetchNoticeProps) {
  if (phase === 'ready') return null

  if (phase === 'loading') {
    // 见文件头: 加载表现由消费点自己负责, 这里不叠第二层转圈。
    return null
  }

  const pad = compact ? '16px' : '32px 24px'

  if (phase === 'error') {
    return (
      <div
        data-testid="fetch-notice"
        data-phase="error"
        style={{ padding: pad, textAlign: 'center' }}
      >
        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{FETCH_NOTICE.error.title}</div>
        <div style={{ color: 'var(--text-secondary)', marginTop: 4 }}>{FETCH_NOTICE.error.hint}</div>
        {error ? (
          <div
            data-testid="fetch-notice-detail"
            style={{ color: 'var(--text-tertiary)', marginTop: 4, fontSize: 12 }}
          >
            {error}
          </div>
        ) : null}
        {onRetry ? (
          <Button size="small" style={{ marginTop: 12 }} onClick={onRetry}>
            {FETCH_NOTICE.error.action}
          </Button>
        ) : null}
      </div>
    )
  }

  if (phase === 'degraded') {
    return (
      <div
        data-testid="fetch-notice"
        data-phase="degraded"
        style={{ padding: pad, textAlign: 'center' }}
      >
        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{FETCH_NOTICE.degraded.title}</div>
        <div style={{ color: 'var(--text-secondary)', marginTop: 4 }}>{FETCH_NOTICE.degraded.hint}</div>
      </div>
    )
  }

  // phase === 'empty' —— 真正的"没有"。消费者自己的措辞 (可能是个 <Empty>)。
  return (
    <div data-testid="fetch-notice" data-phase="empty">
      {emptyText}
      {emptyExtra ? <div style={{ marginTop: 8 }}>{emptyExtra}</div> : null}
    </div>
  )
}

/** 供非 React 场景 (如读屏文案) 复用的相位文案。 */
export function fetchNoticeText(phase: FetchPhase): string {
  if (phase === 'error') return `${FETCH_NOTICE.error.title} —— ${FETCH_NOTICE.error.hint}`
  if (phase === 'degraded') return `${FETCH_NOTICE.degraded.title} —— ${FETCH_NOTICE.degraded.hint}`
  return ''
}

/** Spin 只在少数地方需要 (表格 loading 时)。单独导出, 免得整棵树引 antd。 */
export { Spin }
