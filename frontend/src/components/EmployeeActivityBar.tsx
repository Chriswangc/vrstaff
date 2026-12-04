/**
 * ============================================================
 * EmployeeActivityBar.tsx — 对话流里的"员工正在做什么"
 * ============================================================
 *
 * ⭐ 这个组件存在的原因是一个具体的断头路:
 *   前端 reducer 把 `employee` / `action` / `approval_required` 三个事件
 *   都正确地落进了 store, 但**没有任何组件读它们** —— 管道停在 state,
 *   界面上一个像素都不会变。规格 §6.5 要求的"审批请求实时出现在对话流"
 *   正是在这里兑现。
 *
 * 视觉纪律:
 *   - 只用状态色做语义编码, 不加装饰
 *   - 辉光**只**给"等审批"这一处(全站允许的 4 个位置之一)
 *   - 动作流水用等宽字体 + 风险档着色, 与审计账本的读法一致
 */

import { memo } from 'react'
import { EmployeeAvatar } from './EmployeeAvatar'
import { RISK_TONE_BY_RISK } from './employeesTokens'
import { useChatStore } from '../stores/chat'
import { RISK_LABELS } from '../stores/workforce'
import { cssVars } from '../theme/cssVars'

function EmployeeActivityBarImpl() {
  const employee = useChatStore((s) => s.activeEmployee)
  const actions = useChatStore((s) => s.actions)
  const currentTool = useChatStore((s) => s.currentTool)
  const approval = useChatStore((s) => s.approvalRequest)
  const isStreaming = useChatStore((s) => s.isStreaming)

  // 一个都没有 → 不占任何垂直空间(不留一条空条)
  if (!employee && actions.length === 0 && !currentTool && !approval) return null

  return (
    <div
      data-testid="employee-activity"
      className="chat-employee-activity-panel"
    >
      {/* ---------- 受理人 ---------- */}
      {employee && (
        <div className="chat-activity-assignee">
          <EmployeeAvatar
            employeeId={employee.avatar || employee.employeeId}
            size={22}
            // ⭐ 必须传: 忙碌状态点是"他在干活"唯一的常驻信号。
            //   后端 employee 事件带 status, 这里不接就等于白传。
            status={employee.status}
            title={employee.displayName}
          />
          <span
            className="eab-item-title"
          >
            {employee.displayName}
          </span>
          {employee.title && (
            <span className="chat-activity-assignee-title">
              {employee.title}
            </span>
          )}
        </div>
      )}

      {/* ---------- 正在调用(瞬时) ---------- */}
      {currentTool && (
        <div
          role="status"
          aria-live="polite"
          className="chat-activity-status"
        >
          <span
            className="status-dot-live"
            aria-hidden="true"
          />
          <span
            className="chat-activity-tool"
          >
            {currentTool}
          </span>
          {isStreaming && <span className="chat-activity-running">调用中…</span>}
        </div>
      )}

      {/* ---------- 动作流水 ---------- */}
      {actions.length > 0 && (
        <ul
          className="chat-activity-action-list"
        >
          {actions.map((a, i) => (
            <li
              key={`${a.actionId ?? 'a'}-${i}`}
              className="chat-activity-action-row"
            >
              <span
                className="chat-activity-risk fe-color" style={cssVars({ '--fe-color': RISK_TONE_BY_RISK[a.riskLevel] ?? 'var(--text-tertiary)' })}
              >
                {RISK_LABELS[a.riskLevel]?.text ?? a.riskLevel}
              </span>
              <span
                className="chat-employee-activity-meta"
              >
                {a.toolName}
              </span>
              {a.argsPreview && (
                <span
                  className="chat-activity-args"
                >
                  {a.argsPreview}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}

      {/* ---------- 等人工审批 ----------
          ⭐ 全站仅 4 个位置允许辉光, 这是其中之一(status-ring-pending)。
             它必须显眼 —— 这是**唯一**一个"不处理就动不下去"的时刻。 */}
      {approval && (
        <div
          role="alert"
          data-testid="approval-prompt"
          className="status-ring-pending"
        >
          <span className="chat-activity-pending-label">等审批</span>
          <span className="chat-activity-approval-tool">
            {approval.toolName}
          </span>
          <span className="chat-activity-paused-note">
            任务已挂起, 需管理员批准后自动继续
          </span>
        </div>
      )}
    </div>
  )
}

export const EmployeeActivityBar = memo(EmployeeActivityBarImpl)
