/**
 * ============================================================
 * AgentActivityBar.tsx — 对话流里的智能体轨迹 / 动作 / 审批指示
 * ============================================================
 *
 * ⭐ 2026-12-16 S5: 取代旧 EmployeeActivityBar（虚拟员工退役）。
 *   数据源全部来自本轮 SSE 瞬时态:
 *     · agents        —— 后端 `agent` 事件（主管 → 专家的委派 start/result）
 *     · actions       —— 后端 `action` 事件（动作总线流水, 含风险档）
 *     · currentTool   —— `tool_call` 事件的"正在调用"指示器
 *     · approvalRequest —— `approval_required` 事件（等人工审批）
 *
 * 视觉纪律:
 *   - 只在有内容时占空间（一个都没有 → 返回 null）
 *   - 风险档走 RISK_TONES（theme/semantic.ts 单一来源）, 文案走 RISK_LABELS
 *   - 等审批用 status-ring-pending（全站仅 4 个位置允许辉光）
 * 样式层: styles/views/ops.css (.agent-activity-*)。
 */

import { memo } from 'react'
import { useChatStore } from '../stores/chat'
import { RISK_LABELS } from '../stores/workforce'
import { RISK_TONES } from '../theme/semantic'
import { SemanticTag } from './SemanticTag'
import { cssVars } from '../theme/cssVars'

function AgentActivityBarImpl() {
  const agents = useChatStore((s) => s.agents)
  const actions = useChatStore((s) => s.actions)
  const currentTool = useChatStore((s) => s.currentTool)
  const approval = useChatStore((s) => s.approvalRequest)
  const isStreaming = useChatStore((s) => s.isStreaming)

  if (agents.length === 0 && actions.length === 0 && !currentTool && !approval) return null

  return (
    <div data-testid="agent-activity" className="agent-activity">
      {/* ---------- 智能体委派轨迹 ---------- */}
      {agents.map((a, i) => (
        <div
          key={`${a.agentId}-${a.phase}-${i}`}
          className="agent-activity-row"
          data-testid="agent-trail-row"
        >
          <div className="agent-activity-head">
            <span className="agent-activity-id">{a.agentId}</span>
            {a.parentAgent && (
              <span className="ops-muted">由 {a.parentAgent} 委派</span>
            )}
            {a.phase === 'start' ? (
              <SemanticTag tone="var(--brand-text)" variant="dot">
                执行中
              </SemanticTag>
            ) : a.ok ? (
              <SemanticTag tone="var(--success)" variant="dot">
                完成{a.ms != null ? ` · ${a.ms}ms` : ''}
              </SemanticTag>
            ) : (
              <SemanticTag tone="var(--danger)" variant="solid">
                失败{a.ms != null ? ` · ${a.ms}ms` : ''}
              </SemanticTag>
            )}
          </div>
          {a.task && <div className="agent-activity-task">{a.task}</div>}
          {a.summary && <div className="agent-activity-summary">{a.summary}</div>}
          {a.error && <div className="agent-activity-error">{a.error}</div>}
        </div>
      ))}

      {/* ---------- 正在调用(瞬时) ---------- */}
      {currentTool && (
        <div role="status" aria-live="polite" className="agent-activity-status">
          <span className="status-dot-live" aria-hidden="true" />
          <span className="agent-activity-tool">{currentTool}</span>
          {isStreaming && <span className="ops-muted">调用中…</span>}
        </div>
      )}

      {/* ---------- 动作流水 ---------- */}
      {actions.length > 0 && (
        <ul className="agent-activity-action-list">
          {actions.map((a, i) => (
            <li key={`${a.actionId ?? 'a'}-${i}`} className="agent-activity-action-row">
              <span
                className="agent-activity-risk fe-color"
                style={cssVars({
                  '--fe-color': RISK_TONES[a.riskLevel] ?? 'var(--text-tertiary)',
                })}
              >
                {RISK_LABELS[a.riskLevel]?.text ?? a.riskLevel}
              </span>
              <span className="agent-activity-tool">{a.toolName}</span>
              {a.argsPreview && <span className="agent-activity-args">{a.argsPreview}</span>}
            </li>
          ))}
        </ul>
      )}

      {/* ---------- 等人工审批 ---------- */}
      {approval && (
        <div
          role="alert"
          data-testid="approval-prompt"
          className="agent-activity-pending status-ring-pending"
        >
          <span className="agent-activity-pending-label">等审批</span>
          <span className="agent-activity-approval-tool">{approval.toolName}</span>
          <span className="agent-activity-paused">任务已挂起, 需管理员批准后自动继续</span>
        </div>
      )}
    </div>
  )
}

export const AgentActivityBar = memo(AgentActivityBarImpl)
export default AgentActivityBar
