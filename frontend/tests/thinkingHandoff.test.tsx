/**
 * ============================================================
 * 思考面板的派单/转交渲染 (ThinkingProcess × DispatchStrip)
 * ============================================================
 *
 * 背景: 员工分支此前在真实图路径上零 step 事件(STEP_INFO 闸门不含
 * 员工节点), 思考面板永远看不到名册员工; 通用对话的 a2a 派单是静态
 * "Tag ───▶ Tag"。修通后:
 *   - dispatch 步   → 「意图识别 ─●●●─▶ [拟人头像 财务专员]」
 *   - employee 步   → 名册真身卡(头像 + 姓名 + 工作态)
 *   - handoff 步    → 员工A ─▶ 员工B; 被拒时如实显示"仍由原员工处理"
 *   - a2a 步        → 智能调度 ─▶ 角色卡(徽章 + agent_label, 不冒名员工)
 *
 * 身份纪律: 员工卡只渲染 step.data 里的名册身份; a2a 只渲染角色名。
 */

import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import ThinkingProcess, { type ThinkingStep } from '../src/components/ThinkingProcess'

const dispatchStep: ThinkingStep = {
  step: 'employee_dispatch',
  label: '员工派单',
  desc: '把您的问题分配给合适的数字员工',
  status: 'done',
  data: {
    kind: 'dispatch',
    employee_id: 'finance',
    display_name: '财务专员',
    title: '财务专员',
    avatar: 'finance',
    status: 'idle',
  },
}

const employeeStep: ThinkingStep = {
  step: 'finance_employee',
  label: '财务专员',
  desc: '财务专员',
  status: 'done',
  data: {
    kind: 'employee',
    employee_id: 'finance',
    display_name: '财务专员',
    title: '财务专员',
    avatar: 'finance',
    status: 'busy',
  },
}

const a2aStep: ThinkingStep = {
  step: 'supervisor',
  label: '智能调度',
  desc: '选择最合适的专业 Agent',
  status: 'done',
  data: {
    kind: 'a2a',
    decision: 'business_agent',
    from_agent: '智能调度',
    to_agent: '业务专家',
    tool_suggestion: {},
  },
}

describe('员工派单步 (dispatch)', () => {
  it('渲染流动条: from=意图识别, to=名册员工(拟人头像 + 姓名)', () => {
    const { getByTestId, getByText, getAllByText, getAllByRole } = render(
      <ThinkingProcess mode="static" steps={[dispatchStep]} />,
    )
    expect(getByTestId('dispatch-strip')).toBeTruthy()
    expect(getByText('意图识别')).toBeTruthy()
    // 时间线行 label 与详情卡里各出现一次
    expect(getAllByText('财务专员').length).toBeGreaterThanOrEqual(2)
    // ⭐ 拟人头像在**两处**渲染: 时间线行内(20px) + to 卡里 ——
    //   "是谁在处理"在时间线层面直接可见, 不必展开详情
    expect(getAllByRole('img', { name: '财务专员' }).length).toBe(2)
  })
})

describe('员工受理步 (employee)', () => {
  it('渲染名册真身卡: 姓名 + 岗位 + busy 工作态', () => {
    const { getByText, getAllByText, getAllByRole } = render(
      <ThinkingProcess mode="static" steps={[employeeStep]} />,
    )
    expect(getAllByText('财务专员').length).toBeGreaterThanOrEqual(2)
    expect(getByText('正在处理 · 工作中')).toBeTruthy()
    expect(getAllByRole('img', { name: '财务专员' }).length).toBe(2)
  })
})

describe('员工转交步 (handoff)', () => {
  const prevEmp: ThinkingStep = {
    ...employeeStep,
    data: { ...employeeStep.data, kind: 'employee' },
  }

  it('成功转交: 前后两员工都在流动条上 (A ─▶ B)', () => {
    const handoffStep: ThinkingStep = {
      step: 'handoff',
      label: '员工转交',
      desc: '转交给更合适的岗位',
      status: 'done',
      data: {
        kind: 'handoff',
        employee_id: 'hr_assistant',
        display_name: 'HR 助理',
        title: '人事行政专员',
        avatar: 'hr_assistant',
        status: 'idle',
      },
    }
    const { getByTestId, getAllByText } = render(
      <ThinkingProcess mode="static" steps={[prevEmp, handoffStep]} />,
    )
    expect(getByTestId('dispatch-strip')).toBeTruthy()
    // 财务专员(from 卡) + HR 助理(to 卡) 同时在场
    expect(getAllByText('财务专员').length).toBeGreaterThan(0)
    expect(getAllByText('HR 助理').length).toBeGreaterThan(0)
  })

  it('⭐ 被拒转交: 不画"A ─▶ A"假动作, 如实显示仍由原员工处理 + 原因', () => {
    const rejectedHandoff: ThinkingStep = {
      step: 'handoff',
      label: '员工转交',
      desc: '转交给更合适的岗位',
      status: 'done',
      data: {
        kind: 'handoff',
        employee_id: 'finance',
        display_name: '财务专员',
        title: '财务专员',
        avatar: 'finance',
        status: 'idle',
        handoff_rejected_reason: '超出跳数上限',
      },
    }
    const { container, getByText, queryByTestId } = render(
      <ThinkingProcess mode="static" steps={[prevEmp, rejectedHandoff]} />,
    )
    // 被拒时不渲染 from→to 流动条
    expect(queryByTestId('dispatch-strip')).toBeFalsy()
    // 但仍有一张员工卡 + 如实的原因说明
    expect(container.querySelector('.dispatch-card')).toBeTruthy()
    expect(getByText(/转交未成（超出跳数上限）/)).toBeTruthy()
  })
})

describe('通用对话 a2a 派单步', () => {
  it('动画化派单条: 智能调度 ─▶ 角色卡(agent_label), 不冒名员工', () => {
    const { getByTestId, getAllByText, getByText } = render(
      <ThinkingProcess mode="static" steps={[a2aStep]} />,
    )
    expect(getByTestId('dispatch-strip')).toBeTruthy()
    // 时间线行 label 与 from 卡各出现一次
    expect(getAllByText('智能调度').length).toBeGreaterThanOrEqual(2)
    expect(getByTestId('dispatch-to').textContent).toContain('业务专家')
    // 角色徽标兜底(节点名 → 知/业/技/单)
    expect(getByText('业')).toBeTruthy()
    // 不携带任何员工身份字段
    expect(getByTestId('dispatch-to').textContent).not.toContain('employee')
  })
})
