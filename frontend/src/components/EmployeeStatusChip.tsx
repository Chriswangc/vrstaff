/**
 * ============================================================
 * EmployeeStatusChip.tsx — 员工工作状态徽标
 * ============================================================
 *
 * 语义来源: 后端 /api/employees 的 status 字段是**实时推导**的
 * (有活跃任务 = busy, 见 app/api/tasks.py), 不是写死的标签 ——
 * 所以徽标值得配动画: busy 的点用 .status-dot-live 呼吸,
 * 空闲是静态灰点(不发光, 辉光是状态编码, 空闲不是"状态亮起")。
 *
 * ⭐ working 参数的用途: 员工工作台内已加载了本人任务列表,
 *   任务状态比名册快照更实时 —— 传 working 可覆盖 status 快照,
 *   让"刚派出去的任务"立刻反映到徽标上, 不用等下一次名册轮询。
 *
 * 降级纪律(与名册一致): status 未知时**不渲染**, 不猜。
 */

import type { EmployeeStatus } from './EmployeeAvatar'

interface EmployeeStatusChipProps {
  status?: EmployeeStatus
  /** 实时判定的工作态; 缺省回退 status === 'busy' */
  working?: boolean
}

export default function EmployeeStatusChip({ status, working }: EmployeeStatusChipProps) {
  if (!status) return null

  const isBusy = working ?? status === 'busy'

  return (
    <span
      data-testid="employee-status-chip"
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 6,
        height: 20,
        padding: '0 8px',
        borderRadius: 'var(--radius-full)',
        fontSize: 'var(--text-xs)',
        lineHeight: '20px',
        whiteSpace: 'nowrap',
        ...(isBusy
          ? {
              background: 'var(--success-soft)',
              color: 'var(--success)',
              border: '1px solid transparent',
            }
          : {
              background: 'transparent',
              color: 'var(--text-tertiary)',
              border: '1px solid var(--border-default)',
            }),
      }}
    >
      <span
        aria-hidden="true"
        className={isBusy ? 'status-dot-live' : undefined}
        style={{
          width: 6,
          height: 6,
          borderRadius: '50%',
          background: isBusy ? 'var(--success)' : 'var(--text-disabled)',
          flexShrink: 0,
        }}
      />
      {isBusy ? '工作中' : '空闲'}
    </span>
  )
}
