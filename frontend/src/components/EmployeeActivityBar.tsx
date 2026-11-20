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
      className="eab-block eab-block--d-flex-fd-col-g-space-2-p-space-3-mb-space-3-bg--bi0088"
    >
      {/* ---------- 受理人 ---------- */}
      {employee && (
        <div className="eab-block-ai eab-block-ai--d-flex-ai-center-g-space-2-mw-0">
          <EmployeeAvatar
            employeeId={employee.avatar || employee.employeeId}
            size={22}
            // ⭐ 必须传: 忙碌状态点是"他在干活"唯一的常驻信号。
            //   后端 employee 事件带 status, 这里不接就等于白传。
            status={employee.status}
            title={employee.displayName}
          />
          <span
            className="eab-block-fs eab-block-fs--fs-sm-fw-500-c-primary-mw-0-ov-hidden-tov-ellips-f0jyex"
          >
            {employee.displayName}
          </span>
          {employee.title && (
            <span className="eab-text eab-text--fs-xs-c-muted">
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
          className="eab-row eab-row--d-flex-ai-center-g-space-2-fs-xs-c-secondary"
        >
          <span
            className="status-dot-live"
            aria-hidden="true"
          />
          <span
            className="eab-row-ff eab-row-ff--ff-font-mono-ov-hidden-tov-ellipsis-ws-nowrap"
          >
            {currentTool}
          </span>
          {isStreaming && <span className="eab-text-v eab-text-v--c-muted">调用中…</span>}
        </div>
      )}

      {/* ---------- 动作流水 ---------- */}
      {actions.length > 0 && (
        <ul
          className="eab-block-lst eab-block-lst--lst-none-m-0-p-0-d-flex-fd-col-g-4"
        >
          {actions.map((a, i) => (
            <li
              key={`${a.actionId ?? 'a'}-${i}`}
              className="eab-block-ai-2 eab-block-ai-2--d-flex-ai-baseline-g-space-2-fs-xs-mw-0"
            >
              <span
                className="eab-box eab-box--ff-font-mono-fs2-0-mw-56 fe-color" style={cssVars({ '--fe-color': RISK_TONE_BY_RISK[a.riskLevel] ?? 'var(--text-tertiary)' })}
              >
                {RISK_LABELS[a.riskLevel]?.text ?? a.riskLevel}
              </span>
              <span
                className="eab-row-ff-2 eab-row-ff-2--ff-font-mono-c-secondary-ov-hidden-tov-ellipsis--guf1rf"
              >
                {a.toolName}
              </span>
              {a.argsPreview && (
                <span
                  className="eab-block-c eab-block-c--c-muted-ov-hidden-tov-ellipsis-ws-nowrap-mw-0"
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
          <span className="eab-text-c eab-text-c--c-warning-fs2-0">等审批</span>
          <span className="eab-block-ff eab-block-ff--ff-font-mono-mw-0-ov-hidden-tov-ellipsis-ws-nowrap">
            {approval.toolName}
          </span>
          <span className="eab-text-fs2 eab-text-fs2--c-muted-fs2-0">
            任务已挂起, 需管理员批准后自动继续
          </span>
        </div>
      )}
    </div>
  )
}

export const EmployeeActivityBar = memo(EmployeeActivityBarImpl)
