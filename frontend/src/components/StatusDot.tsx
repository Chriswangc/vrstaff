/**
 * StatusDot — 统一状态点 (brief 组件规范: 小圆点指示灯)
 *
 * 状态语义 (与 theme/semantic.ts 的 WORK_STATE_TONES 同源, 不另立色表):
 *   running 执行中(品牌青蓝·呼吸) / awaiting 等审批(琥珀·呼吸)
 *   idle 空闲(中性·静止) / queued 排队(中性·静止) / unknown 未知(空心)
 *   error 异常(危险红·呼吸)
 *
 * ⚠️ 动效纪律: 只有"在动/在卡"的状态呼吸; 空闲与排队**静止**
 *   (排队是"有活但没动" —— 与办公室场景的同款语义契约);
 *   unknown 用空心点 —— "算不出来"必须与"算出来是空闲"可区分。
 */
import type { CSSProperties } from 'react'
import { cssVars } from '../theme/cssVars'

export type DotState = 'running' | 'awaiting' | 'queued' | 'idle' | 'unknown' | 'error'

const DOT_COLOR: Record<DotState, string> = {
  running: 'var(--brand-text)',
  awaiting: 'var(--warning)',
  queued: 'var(--text-tertiary)',
  idle: 'var(--text-tertiary)',
  unknown: 'transparent',
  error: 'var(--danger)',
}

/** 呼吸 = 状态点在"活着"; 静止 = 没在动 (见文件头纪律) */
const DOT_LIVE: Partial<Record<DotState, string>> = {
  running: 'status-dot-live status-ring-running',
  awaiting: 'status-dot-live status-ring-pending',
  error: 'status-dot-live status-ring-danger',
}

export default function StatusDot({
  state,
  size = 8,
  style,
}: {
  state: DotState
  size?: number
  style?: CSSProperties
}) {
  const live = DOT_LIVE[state] ?? ''
  // ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-a): 声明住在样式层 (.fe-status-dot /
  //   .fe-size / .fe-bg / .fe-border), 这里只送运行时才知道的值。
  const merged = {
    ...style,
    ...cssVars({
      '--fe-size': size,
      '--fe-bg': DOT_COLOR[state],
      // unknown: 空心 = 描边无底, 与"空闲(实心灰)"可区分
      '--fe-border': state === 'unknown' ? '1.5px solid var(--text-tertiary)' : undefined,
    }),
  }
  return (
    <span
      data-testid={`status-dot-${state}`}
      className={`fe-status-dot fe-size fe-bg fe-border${live ? ` ${live}` : ''}`}
      style={merged}
    />
  )
}
