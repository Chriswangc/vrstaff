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
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 'var(--space-2)',
        padding: 'var(--space-3)',
        marginBottom: 'var(--space-3)',
        // ⚠️ 浅色下"凹陷面"是 bg-hover (白卡上的一层浅灰); bg-subtle 是白,
        //   白卡涂白等于这块条子不存在。
        background: 'var(--bg-hover)',
        border: '1px solid var(--border-subtle)',
        borderRadius: 'var(--radius-md)',
      }}
    >
      {/* ---------- 受理人 ---------- */}
      {employee && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', minWidth: 0 }}>
          <EmployeeAvatar
            employeeId={employee.avatar || employee.employeeId}
            size={22}
            // ⭐ 必须传: 忙碌状态点是"他在干活"唯一的常驻信号。
            //   后端 employee 事件带 status, 这里不接就等于白传。
            status={employee.status}
            title={employee.displayName}
          />
          <span
            style={{
              fontSize: 'var(--text-sm)',
              fontWeight: 500,
              color: 'var(--text-primary)',
              minWidth: 0,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {employee.displayName}
          </span>
          {employee.title && (
            <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)' }}>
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
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 'var(--space-2)',
            fontSize: 'var(--text-xs)',
            color: 'var(--text-secondary)',
          }}
        >
          <span
            className="status-dot-live"
            aria-hidden="true"
            style={{
              width: 6,
              height: 6,
              borderRadius: '50%',
              background: 'var(--brand-text)',
              flexShrink: 0,
            }}
          />
          <span
            style={{
              fontFamily: 'var(--font-mono)',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {currentTool}
          </span>
          {isStreaming && <span style={{ color: 'var(--text-tertiary)' }}>调用中…</span>}
        </div>
      )}

      {/* ---------- 动作流水 ---------- */}
      {actions.length > 0 && (
        <ul
          style={{
            listStyle: 'none',
            margin: 0,
            padding: 0,
            display: 'flex',
            flexDirection: 'column',
            gap: 4,
          }}
        >
          {actions.map((a, i) => (
            <li
              key={`${a.actionId ?? 'a'}-${i}`}
              style={{
                display: 'flex',
                alignItems: 'baseline',
                gap: 'var(--space-2)',
                fontSize: 'var(--text-xs)',
                minWidth: 0,
              }}
            >
              <span
                style={{
                  fontFamily: 'var(--font-mono)',
                  color: RISK_TONE_BY_RISK[a.riskLevel] ?? 'var(--text-tertiary)',
                  flexShrink: 0,
                  minWidth: 56,
                }}
              >
                {RISK_LABELS[a.riskLevel]?.text ?? a.riskLevel}
              </span>
              <span
                style={{
                  fontFamily: 'var(--font-mono)',
                  color: 'var(--text-secondary)',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {a.toolName}
              </span>
              {a.argsPreview && (
                <span
                  style={{
                    color: 'var(--text-tertiary)',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    minWidth: 0,
                  }}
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
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 'var(--space-2)',
            padding: 'var(--space-2)',
            marginTop: 2,
            background: 'var(--bg-hover)',
            border: '1px solid var(--warning)',
            borderRadius: 'var(--radius-sm)',
            fontSize: 'var(--text-xs)',
            color: 'var(--text-primary)',
          }}
        >
          <span style={{ color: 'var(--warning)', flexShrink: 0 }}>等审批</span>
          <span style={{ fontFamily: 'var(--font-mono)', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {approval.toolName}
          </span>
          <span style={{ color: 'var(--text-tertiary)', flexShrink: 0 }}>
            任务已挂起, 需管理员批准后自动继续
          </span>
        </div>
      )}
    </div>
  )
}

export const EmployeeActivityBar = memo(EmployeeActivityBarImpl)
