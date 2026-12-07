/**
 * ============================================================
 * EmployeeActivityBar —— 事件 → store → 界面的贯通测试
 * ============================================================
 *
 * ⭐ 这个文件存在的理由是一次真实的翻车:
 *   `chatStoreEmployeeEvents.test.ts` 把 employee / action /
 *   approval_required 三个事件在 **reducer** 里测得滴水不漏, 全绿;
 *   但后端压根不发 `employee` / `task` 事件, 而 ChatWindow **从未渲染**
 *   这些状态 —— 数据停在 store 里, 界面上一个像素都不会变。
 *
 *   也就是说: 当时所有测试都是绿的, 而那条"审批请求实时出现在对话流"的
 *   验收标准**完全没兑现**。根因是**测错了层** —— 风险在组件, 测试在 reducer。
 *
 *   所以这里刻意走**完整通路**: 真事件 → 真 store → 真组件 DOM,
 *   断言的是"用户能看见什么", 不是"状态里存了什么"。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { EmployeeActivityBar } from '../src/components/EmployeeActivityBar'
import { useChatStore } from '../src/stores/chat'

/** 走真实通路: 喂 SSE 事件, 让 reducer 与 store 自己跑 */
function feed(...events: any[]) {
  for (const e of events) useChatStore.getState().handleSSEEvent(e)
}

/**
 * ⭐ 直接把「受理人」写进 store（**不走 SSE 事件**）。
 *
 * ⚠️ 为什么不用 `feed({ type: 'employee', ... })`（2026-12-08 · 切片 4 · 4-8）：
 *   `employee` 事件**后端从不下发**（事件类型全集见 `app/api/chat.py` 的 AST
 *   扫描 = 15 种，`git log --all -S'"type": "employee"'` 全历史零命中）
 *   ⇒ 前端已删掉那条分支（死分支）。
 *   ⇒ 继续喂它 = 让测试**假装**一条契约存在 ⇒ 而真跑时受理人永远不出现
 *   ⇒ 这个文件自己开头就写着"后端压根不发 employee 事件"，却还在喂它。
 *
 * ⇒ 组件的契约是「**给定 activeEmployee 就渲染**」⇒ 直接设状态测它，
 *   SSE 映射那一层由退役口径守卫负责
 *   （`backend/tests/test_sse_event_contract_guard.py`）。
 */
function setEmployee(employee: {
  employee_id: string
  display_name: string
  title?: string
  avatar?: string
  status?: 'busy' | 'idle'
}) {
  useChatStore.setState({
    activeEmployee: {
      employeeId: employee.employee_id,
      displayName: employee.display_name,
      title: employee.title ?? '',
      avatar: employee.avatar ?? employee.employee_id,
      status: employee.status,
    },
  })
}

beforeEach(() => {
  useChatStore.getState().resetTransient()
  cleanup()
})

describe('空态', () => {
  it('⭐ 什么都没有时不渲染任何东西(不留一条空条占位)', () => {
    const { container } = render(<EmployeeActivityBar />)
    expect(container.firstChild).toBeNull()
  })

  it('resetTransient 之后回到空态', () => {
    setEmployee({ employee_id: 'ops', display_name: '运营专员' })
    const first = render(<EmployeeActivityBar />)
    expect(first.container.querySelector('[data-testid="employee-activity"]')).toBeTruthy()
    first.unmount()

    useChatStore.getState().resetTransient()

    const second = render(<EmployeeActivityBar />)
    expect(second.container.firstChild).toBeNull()
    second.unmount()
  })
})

describe('受理人', () => {
  it('显示员工姓名', () => {
    setEmployee({
      employee_id: 'hr_assistant',
      display_name: 'HR 助理',
      title: '人事行政专员',
      avatar: 'hr_assistant',
    })
    render(<EmployeeActivityBar />)
    expect(screen.getByText('HR 助理')).toBeTruthy()
    expect(screen.getByText('人事行政专员')).toBeTruthy()
  })

  it('⭐ 忙碌时状态点带 status-dot-live(唯一的辉光位置之一)', () => {
    setEmployee({ employee_id: 'ops', display_name: '运营专员', status: 'busy' })
    const { container } = render(<EmployeeActivityBar />)
    expect(container.querySelector('.status-dot-live')).toBeTruthy()
  })
})

describe('正在调用', () => {
  it('tool_call 显示工具名, 并带 aria-live 的 status 角色', () => {
    feed({ type: 'tool_call', tool_name: 'query_kpi' })
    render(<EmployeeActivityBar />)
    expect(screen.getByText('query_kpi')).toBeTruthy()
    expect(screen.getByRole('status').getAttribute('aria-live')).toBe('polite')
  })

  it('⭐ action 事件会清掉"正在调用"(两者不该同时显示)', () => {
    feed({ type: 'tool_call', tool_name: 'query_kpi' })
    feed({ type: 'action', tool_name: 'generate_report_draft', risk_level: 'WRITE' })
    render(<EmployeeActivityBar />)
    // 流水里应该只出现 action 的那个工具
    expect(screen.queryByText('query_kpi')).toBeNull()
    expect(screen.getByText('generate_report_draft')).toBeTruthy()
  })
})

describe('动作流水', () => {
  it('⭐ 按风险档显示中文标签, 不是裸英文枚举', () => {
    feed(
      { type: 'action', tool_name: 'query_reimbursement_policy', risk_level: 'READ' },
      { type: 'action', tool_name: 'submit_reimbursement', risk_level: 'EXTERNAL' },
    )
    render(<EmployeeActivityBar />)
    expect(screen.getByText('只读')).toBeTruthy()
    expect(screen.getByText('外部副作用')).toBeTruthy()
  })

  it('⭐ args_preview 会被渲染(用户看得见"他到底动了什么")', () => {
    feed({
      type: 'action',
      tool_name: 'submit_reimbursement',
      risk_level: 'EXTERNAL',
      args_preview: '{"amount":860}',
    })
    render(<EmployeeActivityBar />)
    expect(screen.getByText('{"amount":860}')).toBeTruthy()
  })

  it('多个动作按发生顺序都列出来', () => {
    feed(
      { type: 'action', tool_name: 'first', risk_level: 'WRITE' },
      { type: 'action', tool_name: 'second', risk_level: 'WRITE' },
      { type: 'action', tool_name: 'third', risk_level: 'WRITE' },
    )
    render(<EmployeeActivityBar />)
    for (const t of ['first', 'second', 'third']) {
      expect(screen.getByText(t)).toBeTruthy()
    }
  })
})

describe('⭐ 审批提示 —— 规格 §6.5 的兑现点', () => {
  it('渲染出等审批横幅', () => {
    feed({
      type: 'approval_required',
      tool_name: 'submit_reimbursement',
      risk_level: 'EXTERNAL',
      requested_by: 'dispatcher',
    })
    render(<EmployeeActivityBar />)
    expect(screen.getByTestId('approval-prompt')).toBeTruthy()
    expect(screen.getByText('等审批')).toBeTruthy()
    expect(screen.getByText('submit_reimbursement')).toBeTruthy()
  })

  it('⭐ 用 role="alert" —— 屏读器必须念出来, 这是唯一会"卡住不动"的时刻', () => {
    feed({ type: 'approval_required', tool_name: 'x', risk_level: 'EXTERNAL' })
    render(<EmployeeActivityBar />)
    expect(screen.getByRole('alert')).toBeTruthy()
  })

  it('⭐ 带 status-ring-pending(全站 4 个允许辉光的位置之一)', () => {
    feed({ type: 'approval_required', tool_name: 'x', risk_level: 'EXTERNAL' })
    render(<EmployeeActivityBar />)
    expect(screen.getByTestId('approval-prompt').className).toContain('status-ring-pending')
  })

  it('文案要说清"接下来怎么办", 而不是只说"在等"', () => {
    feed({ type: 'approval_required', tool_name: 'x', risk_level: 'EXTERNAL' })
    render(<EmployeeActivityBar />)
    // 规格要求用户能据此行动: 知道要去批, 以及批完会自动继续
    expect(screen.getByText(/需管理员批准后自动继续/)).toBeTruthy()
  })
})

describe('全链路: 事件 → 界面', () => {
  it('⭐ 一次完整的审批往返在界面上依次可见', () => {
    // 1) 员工受理（⚠️ `employee` 事件已退役 ⇒ 直接设状态，见 setEmployee 的说明）
    setEmployee({
      employee_id: 'finance',
      display_name: '财务专员',
      title: '费用报销归口岗', // 故意与 display_name 不同: 两者同名字符串会让
      avatar: 'finance',     // getByText 命中两个节点而失败, 掩盖真正的断言
      status: 'busy',
    })
    // 2) 他在查口径
    feed({ type: 'tool_call', tool_name: 'query_reimbursement_policy' })
    // 3) 他要提交报销(EXTERNAL) -> 动作流水出现
    feed({
      type: 'action',
      tool_name: 'submit_reimbursement',
      risk_level: 'EXTERNAL',
      status: 'EXECUTED',
    })
    // 4) 触发审批 -> 横幅出现
    feed({
      type: 'approval_required',
      tool_name: 'submit_reimbursement',
      risk_level: 'EXTERNAL',
      requested_by: 'dispatcher',
    })

    render(<EmployeeActivityBar />)

    expect(screen.getByText('财务专员')).toBeTruthy()
    // submit_reimbursement 合理地出现两次: 一次在动作流水, 一次在审批横幅。
    // 断言"至少有一处"而不是"恰好一处" —— 后者会把正确的重复渲染判成 bug。
    expect(screen.getAllByText('submit_reimbursement').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByTestId('approval-prompt')).toBeTruthy()
    // 查口径那个"正在调用"已被 action 清掉, 不该同时挂着
    expect(screen.queryByText('query_reimbursement_policy')).toBeNull()
  })
})
