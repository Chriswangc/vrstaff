/**
 * ============================================================
 * OfficeDesk.tsx — 场景里的一个工位(人 + 桌面 + 名牌)
 * ============================================================
 *
 * ⭐ 为什么状态要分**两处**表达, 而不是一处:
 *   · 头顶徽标(色点/图标) → 一眼扫过去的**色**信号
 *   · 徽标旁的文字        → 同一件事的**文字**信号
 *   颜色不能是唯一通道(色觉障碍 / 打印 / 截图), 文字也不能只有颜色
 *   (那要读第二行才知道是"等审批"还是"执行中")。两处合起来才是可读的。
 *
 * ⭐ 徽标**不是**所有状态都有:
 *   空闲不挂徽标 —— 徽标回答的是"有没有需要你留意的事",
 *   而空闲恰恰是"没有事"。给每个工位都挂一枚徽标,
 *   徽标就不再是信号, 只是装饰。
 *   空闲仍然有文字("空闲"), 信息没丢, 只是不吵。
 *
 * ⚠️ 等审批的**独立徽标**(office-pending-*)与主状态不互相吞:
 *   一个人完全可能"正在执行"同时"还有一个卡在审批闸上"。
 *   只留一个状态就必然丢掉一件真信息(见 backend/app/tasks/office.py 的说明)。
 *
 * ⚠️ 交互用 div+role=button 而不是 <button>:
 *   里面是 block 级内容, <button> 的内容模型只允许 phrasing content。
 *   语义上它是一个可聚焦、可键盘触发的按钮。
 * ============================================================
 */

import { WORK_STATE_LABELS } from '../stores/workforce'
import { workStateTone } from '../theme/semantic'
import OfficeDeskArt from './OfficeDeskArt'
import type { OfficeEmployee, WorkState } from '../api/office'
import { cssVars } from '../theme/cssVars'

interface OfficeDeskProps {
  employee: OfficeEmployee
  onOpen: (employeeId: string) => void
}

/**
 * ⭐ 徽标类名后缀。
 * `awaiting_approval` → `pending`: 与全站既有词汇同源
 * (--glow-pending / --warning 都是"卡着等人"这一语义),
 * 而不是把状态机取值直接拼进类名。
 */
const BADGE_SUFFIX: Partial<Record<WorkState, string>> = {
  running: 'running',
  awaiting_approval: 'pending',
  queued: 'queued',
  unknown: 'unknown',
}

/** 徽标图标(纯图形, 颜色由 currentColor 继承) */
function BadgeIcon({ suffix }: { suffix: string }) {
  if (suffix === 'running') {
    // 三根递增的柱子 = "有活动"
    return (
      <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
        <rect x="2" y="9" width="3" height="5" rx="1.5" fill="currentColor" />
        <rect x="6.5" y="5.5" width="3" height="8.5" rx="1.5" fill="currentColor" />
        <rect x="11" y="2" width="3" height="12" rx="1.5" fill="currentColor" />
      </svg>
    )
  }
  if (suffix === 'pending') {
    // 感叹号 = "卡着等人"
    return (
      <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
        <path
          d="M8 2 L15 14 H1 Z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinejoin="round"
        />
        <path d="M8 6.5 V10" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="8" cy="12" r="1.1" fill="currentColor" />
      </svg>
    )
  }
  if (suffix === 'queued') {
    // 空心环 = "有活但没动"(静止, 没有任何动画)
    return (
      <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
        <circle cx="8" cy="8" r="4.5" fill="none" stroke="currentColor" strokeWidth="2" />
      </svg>
    )
  }
  // unknown: 问号 = "算不出来"
  return (
    <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
      <path
        d="M6 6.2 C6 4.4 7.1 3.2 8.6 3.2 C10.1 3.2 11.2 4.3 11.2 5.7 C11.2 7.4 9.4 7.7 8.9 9.1"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <circle cx="8.6" cy="12" r="1.1" fill="currentColor" />
    </svg>
  )
}

/** 悬停卡上的一句话(没有当前任务时也要说清楚"为什么没有") */
function hoverHint(employee: OfficeEmployee, state: WorkState): string {
  if (employee.current_task) return `在办：${employee.current_task.title}`
  if (state === 'idle') return '手头没有活'
  if (state === 'unknown') return '算不出他在干什么'
  // ⭐ 排队时把件数说清楚: 牌上的 ×N 是"他手上有几件事在等",
  //   **不是**队列名次(任务按任务排队, 不按人排队)。
  if (state === 'queued') return `排队中 · ${employee.active_task_count} 项任务待跑`
  return '没有进行中的任务'
}

export default function OfficeDesk({ employee, onOpen }: OfficeDeskProps) {
  // ⚠️ work_state 缺失/认不出 → 一律按 unknown 处理(不猜)。
  const state: WorkState = employee.work_state ?? 'unknown'
  const label = WORK_STATE_LABELS[state] ?? WORK_STATE_LABELS.unknown
  const badgeSuffix = BADGE_SUFFIX[state]
  // ⭐ 等审批徽标: 主状态**不是**等审批时才显示 ——
  //   主状态已经是等审批时, 头顶那枚琥珀徽标已经说清楚了, 再挂一枚是重复啰嗦。
  const showPendingBadge = employee.waiting_approval_count > 0 && state !== 'awaiting_approval'

  // ⭐ 徽标类名。
  //   等审批额外挂 `office-badge-breathe`(opacity 呼吸, **不是**辉光):
  //   全站辉光预算只有 4 处且已经占满, 而"卡着等人批"恰好需要一种
  //   "要你介入"的持续信号 —— 呼吸能保留它, 且不新增辉光。
  const badgeClasses = badgeSuffix
    ? [
        'office-badge',
        `office-badge-${badgeSuffix}`,
        badgeSuffix === 'pending' ? 'office-badge-breathe' : '',
      ]
        .filter(Boolean)
        .join(' ')
    : ''

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onOpen(employee.employee_id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onOpen(employee.employee_id)
        }
      }}
      className="office-desk-cell office-desk"
      data-testid={`office-desk-${employee.employee_id}`}
      data-work-state={state}
      aria-label={`${employee.display_name} · ${employee.title || '未声明岗位'} · ${label}`}
    >
      <div className="office-desk-stage">
        <OfficeDeskArt
          employeeId={employee.avatar || employee.employee_id}
          state={state}
          activeTaskCount={employee.active_task_count}
        />

        {/* ⭐ 独立的等审批徽标(与主状态不互相吞) */}
        {showPendingBadge && (
          <span
            className="office-pending-badge"
            data-testid={`office-pending-${employee.employee_id}`}
          >
            等审批 {employee.waiting_approval_count}
          </span>
        )}

        {/* 悬停卡: 悬停/聚焦时浮出"此刻在办什么" */}
        <div className="office-hover-card">{hoverHint(employee, state)}</div>
      </div>

      {/* ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P1-4 / O-3): 状态牌与名牌**合并成一体**。
          此前状态牌浮在**人像正上方** (实测 y=427), 名牌在**人像正下方**
          (y=601) ⇒ 中间隔着 174px 的人像与桌子 ⇒ 看一个人要来回跳两趟。
          ⇒ 现在状态牌就在名牌上方 (同一块牌里), 垂直距离 ≤ 24px。
          ⭐ 徽标(色/形) + 文字两处表达仍然都在: 颜色不能是唯一通道
            (色觉障碍 / 打印 / 截图), 文字也不能只有颜色。 */}
      <div className="office-nameplate">
        {/* 状态 (色/形) + 文字 (读得出) */}
        <div className="office-state-line">
          {badgeSuffix && (
            <span className={badgeClasses} aria-hidden="true">
              <BadgeIcon suffix={badgeSuffix} />
            </span>
          )}
          <span
            className="office-state-caption fe-color"
            style={cssVars({ '--fe-color': workStateTone(state) })}
            data-testid={`office-state-${employee.employee_id}`}
          >
            {label}
          </span>
        </div>

        <span className="office-nameplate-name">{employee.display_name}</span>
        {/* ⭐ 姓名与岗位**同名时不渲染第二行** —— 多数员工的姓名就是岗位
            ("财务专员 / 财务专员"), 第二行是废话, 白占 14px 高度。 */}
        {employee.display_name !== employee.title && (
          <span className="office-nameplate-title">{employee.title || '未声明岗位'}</span>
        )}
      </div>
    </div>
  )
}

/**
 * ⭐ 空工位。
 *
 * ⚠️ class 里**刻意不带** `office-desk`:
 *   守卫按 `.office-desk` 数"有人的工位"(6), 空位不参与计数。
 * ⚠️ testid 也刻意避开 `office-desk-` 前缀:
 *   否则 `getAllByTestId(/^office-desk-/)` 会把空位一起数进来,
 *   工位顺序断言就废了。
 * ⚠️ 空位不可点击、无角色、无名牌、没有人 —— 它不是"一个待激活的按钮"。
 */
export function OfficeEmptyDesk({ index }: { index: number }) {
  return (
    <div className="office-desk-cell office-desk-empty" data-testid={`office-empty-desk-${index}`}>
      <div className="office-desk-stage">
        <OfficeDeskArt employeeId="" state="unknown" activeTaskCount={0} empty />
      </div>
    </div>
  )
}
