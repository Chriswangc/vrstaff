/**
 * ============================================================
 * OfficeDeskCard.tsx — 办公室里的一个工位卡
 * ============================================================
 *
 * ⭐ 为什么卡顶有一条活动条, 而不是复用头像外圈的 .avatar-pulse:
 *   头像脉冲已经在名册卡与侧栏里用着了 —— 如果办公室页只靠它,
 *   这一页与名册页**看不出区别**, "办公室"就退化成了名册的翻版。
 *   把状态动效放在**卡片这一层**, 于是"一眼扫过去, 谁在动、谁卡住了"
 *   才成为可读信息。
 *
 * ⭐ 四态 → 视觉(与后端 app/tasks/office.py 的判定严格一一对应):
 *   running           → 卡顶品牌色扫动条
 *   awaiting_approval → 卡片外圈琥珀环脉冲(全站仅 4 处允许辉光之一)
 *   queued            → 卡顶静态灰点
 *   idle              → 无
 *   unknown           → 无 + 文案"状态未知"(不猜)
 *
 * ⚠️ 等审批的**独立徽标**: 主状态回答"在不在动", 徽标回答"有没有卡住"。
 *   两者都存在时(既在执行、又有人等批), 徽标照常显示 ——
 *   二选一就会丢信息(见 stores/office.ts 的说明)。
 */

import { EmployeeAvatar } from './EmployeeAvatar'
import { SemanticTag } from './SemanticTag'
import { WORK_STATE_LABELS } from '../stores/workforce'
import { workStateTone } from '../theme/semantic'
import type { OfficeEmployee } from '../api/office'

interface OfficeDeskCardProps {
  employee: OfficeEmployee
  onOpen: (employeeId: string) => void
}

/** 卡顶活动条: 按工作态渲染扫动条 / 静态灰点 / 无 */
function ActivityBar({ state }: { state: string }) {
  if (state === 'running') {
    return (
      <div className="office-activity-track" aria-hidden="true">
        <div className="office-activity-scan" />
      </div>
    )
  }
  if (state === 'queued') {
    return (
      <div
        style={{ display: 'flex', alignItems: 'center', height: 3 }}
        aria-hidden="true"
      >
        <span className="office-activity-dot" />
      </div>
    )
  }
  // idle / unknown / awaiting_approval → 等审批的视觉由卡片外圈的琥珀环承担
  return <div style={{ height: 3 }} aria-hidden="true" />
}

export default function OfficeDeskCard({ employee, onOpen }: OfficeDeskCardProps) {
  const state = employee.work_state ?? 'unknown'
  const label = WORK_STATE_LABELS[state] ?? WORK_STATE_LABELS.unknown
  const tone = workStateTone(state)
  const isPending = state === 'awaiting_approval'
  // ⭐ 等审批徽标: 主状态**不是**等审批时才显示 —— 主状态已经是等审批时
  //   活动条(琥珀环)已经把这件事说清楚了, 再挂一枚徽标是重复啰嗦。
  const showPendingBadge = employee.waiting_approval_count > 0 && !isPending

  const classes = ['office-desk', isPending ? 'office-desk-pending' : '']
    .filter(Boolean)
    .join(' ')

  return (
    // ⭐ 用 div+role=button 而不是 <button>: 卡片里有 <dl>/<div> 这些 block
    //   元素, <button> 的内容模型只允许 phrasing content —— 无效 HTML。
    //   一句话总之: 语义上它是链接, 只需要可焦点 + 键盘可达。
    //   (与 EmployeesRoster.tsx 的工位卡同款写法。)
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
      className={`${classes} panel-hover`}
      data-testid={`office-desk-${employee.employee_id}`}
      data-work-state={state}
    >
      <ActivityBar state={state} />

      <div className="office-desk-head">
        {/* ⭐⚠️ **故意不传 status**: EmployeeAvatar 的 status 只有 busy/idle 两档,
            而 busy 会把"执行中 / 等审批 / 排队待跑"全画成同一盏绿灯 ——
            于是"卡着等人批"的人看起来跟"正在干活"的人一模一样, 那就毁了
            四态的意义。办公室的状态表达在**卡顶活动条**上, 头像只负责长相。 */}
        <EmployeeAvatar
          employeeId={employee.avatar || employee.employee_id}
          size={48}
          title={employee.display_name}
        />
        <div className="office-desk-ident">
          <div className="office-desk-name">{employee.display_name}</div>
          <div className="office-desk-title">{employee.title || '未声明岗位'}</div>
        </div>
        <div className="office-desk-badges">
          {/* 状态标签: 自绘而不是 SemanticTag —— 它要带状态色文字,
              而 SemanticTag 的软底是给"徽标"用的弱信息。 */}
          <span
            className="office-state-label"
            style={{ color: tone }}
            data-testid={`office-state-${employee.employee_id}`}
          >
            {label}
          </span>
          {showPendingBadge && (
            // ⚠️ SemanticTag 的 props 是封闭的(不接 data-testid), 所以测试钩子
            //   挂在外层 span 上, 而不是硬塞一个它不认的属性。
            <span data-testid={`office-pending-${employee.employee_id}`}>
              <SemanticTag
                tone="var(--warning)"
                title="有任务卡在审批闸上, 等人批准"
              >
                等审批 {employee.waiting_approval_count}
              </SemanticTag>
            </span>
          )}
        </div>
      </div>

      {/* 当前任务: 一行, 多了就挤爆卡片 */}
      <div className="office-desk-task">
        {employee.current_task ? (
          <>
            <span className="office-desk-task-label">在办</span>
            <span className="office-desk-task-title">{employee.current_task.title}</span>
          </>
        ) : (
          <span className="office-desk-task-empty">
            {state === 'idle' ? '手头没有活' : '没有进行中的任务'}
          </span>
        )}
      </div>

      {/* 最近动作: 只显示"动过什么", 不回显参数正文(那是审计账本的职责) */}
      {employee.last_action && (
        <div className="office-desk-action">
          <span className="office-desk-action-tool">{employee.last_action.tool_name}</span>
          <span className="office-desk-action-meta">
            第 {employee.last_action.step_index + 1} 步 · {employee.last_action.status}
          </span>
        </div>
      )}
    </div>
  )
}
