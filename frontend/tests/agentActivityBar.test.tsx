/**
 * ============================================================
 * agentActivityBar.test.tsx — 对话页智能体活动条 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. 全空 → 不占位 (返回 null);
 *   2. 专家轨迹: agent id / 委派来源 / 执行中 / 完成(含耗时) / 摘要;
 *   3. 正在调用工具 + 动作流水 (风险档翻中文);
 *   4. 等人工审批 → 醒目提示 (角色是 alert)。
 */

import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'

const { useChatStore } = await import('../src/stores/chat')
const { default: AgentActivityBar } = await import('../src/components/AgentActivityBar')

beforeEach(() => {
  useChatStore.setState({
    agents: [],
    actions: [],
    currentTool: null,
    approvalRequest: null,
    isStreaming: false,
  })
})

afterEach(() => {
  cleanup()
})

describe('AgentActivityBar — 主管 + 专家轨迹', () => {
  it('全空时不渲染 (不占位)', () => {
    const { container } = render(<AgentActivityBar />)
    expect(container.firstChild).toBeNull()
  })

  it('展示委派轨迹: 执行中 + 完成(耗时/摘要)', () => {
    useChatStore.setState({
      agents: [
        { agentId: 'diagnostician', parentAgent: 'ops_lead', phase: 'start', task: '诊断泵振动' },
        { agentId: 'diagnostician', parentAgent: 'ops_lead', phase: 'result', ok: true, ms: 120, summary: '轴承磨损' },
      ],
    })
    render(<AgentActivityBar />)
    const rows = screen.getAllByTestId('agent-trail-row')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('diagnostician')
    expect(rows[0].textContent).toContain('由 ops_lead 委派')
    expect(rows[0].textContent).toContain('执行中')
    expect(rows[1].textContent).toContain('完成 · 120ms')
    expect(rows[1].textContent).toContain('轴承磨损')
  })

  it('失败轨迹标失败并显示错误原文', () => {
    useChatStore.setState({
      agents: [
        { agentId: 'verifier', parentAgent: 'ops_lead', phase: 'result', ok: false, ms: 30, error: '预算耗尽' },
      ],
    })
    render(<AgentActivityBar />)
    const row = screen.getByTestId('agent-trail-row')
    expect(row.textContent).toContain('失败 · 30ms')
    expect(row.textContent).toContain('预算耗尽')
  })

  it('正在调用工具 + 动作流水 (风险档翻中文)', () => {
    useChatStore.setState({
      currentTool: 'equipment.start_pump',
      actions: [
        {
          actionId: 1,
          toolName: 'equipment.start_pump',
          serverId: 'equipment',
          riskLevel: 'WRITE',
          status: 'EXECUTED',
          argsPreview: '{"asset_no":"EQ-0001"}',
        },
      ],
    })
    render(<AgentActivityBar />)
    expect(screen.getByRole('status').textContent).toContain('equipment.start_pump')
    expect(screen.getByText('可逆写')).toBeTruthy()
    expect(screen.getByText('{"asset_no":"EQ-0001"}')).toBeTruthy()
  })

  it('等人工审批 → alert 提示工具名', () => {
    useChatStore.setState({
      approvalRequest: {
        actionId: 2,
        toolName: 'equipment.esd',
        riskLevel: 'DESTRUCTIVE',
        requestedBy: 'ops_lead',
        at: 1,
      },
    })
    render(<AgentActivityBar />)
    const prompt = screen.getByTestId('approval-prompt')
    expect(prompt.getAttribute('role')).toBe('alert')
    expect(prompt.textContent).toContain('等审批')
    expect(prompt.textContent).toContain('equipment.esd')
  })
})
