/**
 * ============================================================
 * railPersonList.test.tsx — 左栏人员不重复 (2026-11-19 批次 UX-v3 · PRD F-12)
 * ============================================================
 *
 * ⭐⭐ 守的是 PRD F-12 的两条验收:
 *   F-12-a 左栏工位组与「全部员工」画布的**信息差**明确:
 *         左栏只给「谁在忙 + 进工作台」, 画布给「岗位职责 / 能力 / 可转交」全量;
 *         **两处不得展示同一段职责描述**。
 *   「左栏里同一批人只列一次」 —— 同一个人不能在左栏里出现两回。
 *
 * ⭐ 为什么这两条要**钉进守卫**而不是只写在文档里:
 *   左栏条目与名册卡读的是**同一份名册** ⇒ 哪天有人"顺手"把岗位/职责
 *   也搬进左栏 (看起来"信息更全"), 两处就开始说同一句话 ⇒
 *   用户在左栏扫一遍就已经读完全部信息, 名册页变成"同一段话的第二遍"。
 *   ⇒ 这类退化**不会报错、不会变红**, 只会慢慢发生 ⇒ 必须有守卫。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 它断言的是"左栏条目里没有职责文案"
 *   与"同一个人只出现一次", 不是"页面上长什么样"。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import ModuleRail from '../src/shell/ModuleRail'
import EmployeesRoster from '../src/components/EmployeesRoster'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'
import { useNavigationStore } from '../src/stores/navigation'
import type { EmployeeItem } from '../src/api/tasks'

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
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
  useNavigationStore.setState({ pendingView: null, pendingEmployeeId: null })
})

function renderRail() {
  return render(
    <ModuleRail
      module="workforce"
      view="office"
      activeEmployeeId={null}
      collapsed={false}
      onCollapsedChange={() => {}}
      onModuleChange={() => {}}
      onNavigate={() => {}}
      onOpenEmployee={() => {}}
    />,
  )
}

describe('左栏人员不重复 (PRD F-12)', () => {
  it('⭐⭐⭐ 同一个人在左栏里**只出现一次**', () => {
    const { container } = renderRail()
    const items = [...container.querySelectorAll('[data-testid^="rail-employee-"]')]
    const ids = items.map((el) => el.getAttribute('data-testid'))
    expect(ids.length, '左栏一条员工条目都没有').toBeGreaterThan(0)
    expect(
      ids.length,
      `同一个人左栏出现了两次: ${ids.join(', ')} ⇒ 同一批人被列了两遍`,
    ).toBe(new Set(ids).size)
    // 而且每个员工**都**在 (不是只列了其中几个)
    expect(ids.sort()).toEqual(['rail-employee-finance', 'rail-employee-sales'])
  })

  it('⭐⭐⭐ 左栏条目**不含**岗位与职责文案 (信息差: 左栏只给"谁在忙 + 进工作台")', () => {
    const { container } = renderRail()
    for (const id of ['finance', 'sales']) {
      const row = container.querySelector(`[data-testid="rail-employee-${id}"]`)
      expect(row, `左栏没有 ${id}`).toBeTruthy()
      const text = row?.textContent ?? ''
      // 姓名在 (那是"这是谁")
      expect(text, `左栏条目里连姓名都没有了`).toContain(
        id === 'finance' ? FINANCE.display_name : SALES.display_name,
      )
      // 岗位与职责**不在** (那是画布的活)
      expect(text, `左栏条目里出现了岗位文案 ⇒ 与名册卡重复`).not.toContain(
        id === 'finance' ? FINANCE.title : '报销结算专员',
      )
      expect(text, `左栏条目里出现了职责描述 ⇒ 与名册卡重复`).not.toContain(
        id === 'finance' ? FINANCE.description : '跟进客户线索与订单流转',
      )
    }
  })

  it('⭐⭐ 画布那一侧**确实**有职责文案 (信息差不是"两边都没有")', () => {
    render(<EmployeesRoster />)
    const card = screen.getByTestId('employee-card-finance')
    expect(card.textContent).toContain('负责报销单初审与结算单复核')
    expect(card.textContent).toContain('报销结算专员')
  })
})
