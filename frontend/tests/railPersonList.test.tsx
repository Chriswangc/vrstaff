/**
 * ============================================================
 * railPersonList.test.tsx — 工位列表人员不重复 (2026-12-15 更新)
 * ============================================================
 *
 * ⭐⭐ 工位列表从应用左栏搬进设置页 (设置 → 虚拟员工 → 工位) 后,
 *   PRD F-12 的两条验收继续成立:
 *   · 同一个人只列一次；
 *   · 列表条目不含岗位与职责文案（那是「全部员工」画布的活）。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { App as AntApp } from 'antd'
import SettingsPage from '../src/components/SettingsPage'
import EmployeesRoster from '../src/components/EmployeesRoster'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'
import { useNavigationStore } from '../src/stores/navigation'
import type { EmployeeItem } from '../src/api/tasks'

vi.mock('../src/api/documents', () => ({
  getDocuments: vi.fn(async () => ({ documents: [] })),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateDocumentPermissions: vi.fn(),
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

const FINANCE: EmployeeItem = {
  employee_id: 'finance',
  display_name: '财务专员',
  title: '报销结算专员',
  node: 'finance_employee',
  handoff_targets: [],
  description: '负责报销单初审与结算单复核',
  avatar: 'finance',
  status: 'busy',
  capabilities: [],
  duties: [],
  work_state: 'running',
} as EmployeeItem

const SALES: EmployeeItem = {
  employee_id: 'sales',
  display_name: '销售助理',
  title: '销售助理',
  node: 'sales_employee',
  handoff_targets: [],
  description: '跟进客户线索与订单流转',
  avatar: 'sales',
  status: 'idle',
  capabilities: [],
  duties: [],
  work_state: 'idle',
} as EmployeeItem

beforeEach(() => {
  useWorkforceStore.setState({ employees: [FINANCE, SALES], loadingRoster: false, rosterError: null })
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'], permissions: [] } as any })
  useNavigationStore.setState({ pendingView: null, pendingEmployeeId: null })
})

function renderSettings(over: Partial<React.ComponentProps<typeof SettingsPage>> = {}) {
  return render(
    <AntApp>
      <SettingsPage
        activeEmployeeId={null}
        onNavigate={() => {}}
        onOpenEmployee={() => {}}
        {...over}
      />
    </AntApp>,
  )
}

describe('设置页工位列表 · 人员不重复 (PRD F-12)', () => {
  it('⭐⭐⭐ 同一个人在工位里**只出现一次**', () => {
    const { container } = renderSettings()
    const items = [...container.querySelectorAll('[data-testid^="rail-employee-"]')]
    const ids = items.map((el) => el.getAttribute('data-testid'))
    expect(ids.length, '设置页工位里一条员工条目都没有').toBeGreaterThan(0)
    expect(
      ids.length,
      `同一个人出现了两次: ${ids.join(', ')}`,
    ).toBe(new Set(ids).size)
    expect(ids.sort()).toEqual(['rail-employee-finance', 'rail-employee-sales'])
  })

  it('⭐⭐⭐ 列表条目**不含**岗位与职责文案 (左栏只给"谁在忙 + 进工作台")', () => {
    const { container } = renderSettings()
    for (const id of ['finance', 'sales']) {
      const row = container.querySelector(`[data-testid="rail-employee-${id}"]`)
      expect(row, `设置页没有 ${id}`).toBeTruthy()
      const text = row?.textContent ?? ''
      expect(text).toContain(id === 'finance' ? FINANCE.display_name : SALES.display_name)
      expect(text).not.toContain(id === 'finance' ? FINANCE.title : '报销结算专员')
      expect(text).not.toContain(id === 'finance' ? FINANCE.description : '跟进客户线索与订单流转')
    }
  })

  it('点员工条目 → onOpenEmployee(员工 id)', () => {
    const seen: string[] = []
    renderSettings({ onOpenEmployee: (id) => seen.push(id) })
    fireEvent.click(screen.getByTestId('rail-employee-finance'))
    expect(seen).toEqual(['finance'])
  })

  it('⭐⭐ 画布那一侧**确实**有职责文案 (信息差不是"两边都没有")', () => {
    render(<EmployeesRoster />)
    const card = screen.getByTestId('employee-card-finance')
    expect(card.textContent).toContain('负责报销单初审与结算单复核')
    expect(card.textContent).toContain('报销结算专员')
  })
})
