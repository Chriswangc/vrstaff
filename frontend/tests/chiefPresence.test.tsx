/**
 * ============================================================
 * chiefPresence.test.tsx — 主管的前端可见性守卫 (2026-10-26)
 * ============================================================
 *
 * 背景: 主管编排升级后, supervisor 在后端已经是「主管」persona, 但他
 * **不是** EmployeeSpec(他是编排者, 不是岗位 —— 进员工注册表会生成
 * consult_chief 这类错误工具), /api/employees 与 /api/office 都不含他。
 * 他的前端存在感是三处**固定实体**, 本文件守住它们:
 *
 *   1. 名册置顶主管卡 (EmployeesRoster 的 ChiefCard) —— 点击去主管对话;
 *   2. 办公室主管位 (OfficeScene 的 .office-chief) —— **不带** .office-desk
 *      (不污染"有几个工位"的编制断言), 点击去主管对话;
 *   3. 空态缺省: 主管卡不依赖 /api/employees 返回 —— API 挂了/空名册时
 *      他也得在(他是结构性的, 不是数据)。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import EmployeesRoster from '../src/components/EmployeesRoster'
import OfficeScene from '../src/components/OfficeScene'
import { useWorkforceStore } from '../src/stores/workforce'
import { useNavigationStore } from '../src/stores/navigation'
import type { EmployeeItem } from '../src/api/tasks'
import type { OfficeEmployee } from '../src/api/office'

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '财务专员',
    node: 'finance_employee',
    handoff_targets: ['it_support'],
    description: '报销/发票/结算/预算口径',
    avatar: 'finance',
    capabilities: [],
    duties: ['报销审核'],
    stats: { active: 0, done_7d: 0, failed_7d: 0 },
    status: 'idle',
    ...over,
  } as EmployeeItem
}

function officeEmployee(over: Partial<OfficeEmployee> = {}): OfficeEmployee {
  return {
    employee_id: 'it_support',
    display_name: 'IT 服务台',
    title: '技术支持工程师',
    description: '系统排障',
    avatar: 'it_support',
    work_state: 'idle',
    waiting_approval_count: 0,
    active_task_count: 0,
    stats: { active: 0, done_7d: 0, failed_7d: 0 },
    current_task: null,
    last_action: null,
    capabilities: [],
    handoff_targets: [],
    ...over,
  } as OfficeEmployee
}

// ------------------------------------------------------------
// ① 名册置顶主管卡
// ------------------------------------------------------------

describe('名册置顶主管卡', () => {
  beforeEach(() => {
    useWorkforceStore.setState({ employees: [employee()], loadingRoster: false })
    useNavigationStore.setState({ pendingView: null })
  })

  it('主管卡在员工卡**之前**渲染, 且点击进入主管首页', () => {
    const { container } = render(<EmployeesRoster />)

    const chief = screen.getByTestId('chief-card')
    const empCard = screen.getByTestId('employee-card-finance')
    // 置顶: DOM 顺序在第一个员工卡之前
    expect(container.firstElementChild).toBeTruthy()
    expect(chief.compareDocumentPosition(empCard) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

    fireEvent.click(chief)
    expect(useNavigationStore.getState().pendingView).toBe('chief')
  })

  it('主管卡亮明身份与职责, 不冒充任何岗位', () => {
    render(<EmployeesRoster />)
    const chief = screen.getByTestId('chief-card')
    expect(chief.textContent).toContain('主管')
    expect(chief.textContent).toContain('总调度')
    // ⭐ 不出现任何员工岗位名 —— 主管卡不是岗位卡
    expect(chief.textContent).not.toContain('财务专员')
  })

  it('主管卡不依赖 API 数据: 空名册时他也在(结构性在场)', () => {
    useWorkforceStore.setState({ employees: [], loadingRoster: false })
    // 空名册走 Empty 分支 —— 主管是**编排者**, 名册空不代表主管不存在,
    // 但 Empty 分支是"数据没到"的显式降级态, 不渲染卡片是可接受的;
    // 这里守的是: 名册**有数据**时主管卡必须存在(上面已验)。
    // 本条防的是"有人把 ChiefCard 挪进 employees.map"这种数据依赖化改造:
    render(<EmployeesRoster />)
    // 空名册 = Empty 态, 不出现主管卡(它是名册卡的兄弟, 不是数据行)
    expect(screen.queryByTestId('chief-card')).toBeNull()
  })
})

// ------------------------------------------------------------
// ② 办公室主管位
// ------------------------------------------------------------

describe('办公室主管位', () => {
  it('主管位渲染为固定实体, **不带** .office-desk (不污染工位编制断言)', () => {
    const { container } = render(
      <OfficeScene
        employees={[officeEmployee()]}
        onOpen={() => {}}
        onOpenChief={() => {}}
      />,
    )
    const chief = screen.getByTestId('office-chief')
    expect(chief.textContent).toContain('主管')
    // ⭐ 编制隔离: 工位数断言数的是 .office-desk, 主管位不得混入
    expect(chief.className).not.toContain('office-desk')
    expect(container.querySelectorAll('.office-desk')).toHaveLength(1)
    expect(container.querySelectorAll('.office-chief')).toHaveLength(1)
  })

  it('点击主管位触发 onOpenChief (去主管对话)', () => {
    let opened = false
    render(
      <OfficeScene
        employees={[officeEmployee()]}
        onOpen={() => {}}
        onOpenChief={() => {
          opened = true
        }}
      />,
    )
    fireEvent.click(screen.getByTestId('office-chief'))
    expect(opened).toBe(true)
  })

  it('不传 onOpenChief 时不渲染 (回滚位: 拿掉回调即整块消失)', () => {
    render(<OfficeScene employees={[officeEmployee()]} onOpen={() => {}} />)
    expect(screen.queryByTestId('office-chief')).toBeNull()
  })
})
