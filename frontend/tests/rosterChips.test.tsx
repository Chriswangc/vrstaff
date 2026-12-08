/**
 * ============================================================
 * rosterChips.test.tsx — 名册能力 chip 与汇总条 (2026-11-19 批次 UX-v3)
 *   设计 P0-11 ((demo) 改 DemoBadge + chip 中性色) / P1-9 (页头汇总条)
 * ============================================================
 *
 * ⭐⭐ 守的是设计 R-1 / P0-11:
 *   能力 chip 此前把 "(demo)" 当**普通文本**渲染, 且**按 risk 档染色**
 *   (实测同一排里橙红字 / 红字 / 灰字混着) ⇒ 用户读成"这几个能力出错了"。
 *   ⇒ 演示标记走 DemoBadge (R-8), 文字色**统一中性**,
 *     风险档信息留在 title 里(需要时能查)。
 *
 * ⭐⭐ P1-9: 名册页首屏原本只有一句"点任意员工进入他的工作台" ⇒
 *   用户读不出"这一屏有多少人、各自什么状态" ⇒ 页头补一条汇总。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 它断言的是"chip 里没有 (demo) 字面量"
 *   与"有 DemoBadge / 有汇总条", 不是"页面上长什么样"。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import EmployeesRoster from '../src/components/EmployeesRoster'
import { useWorkforceStore } from '../src/stores/workforce'
import { useNavigationStore } from '../src/stores/navigation'
import type { EmployeeItem } from '../src/api/tasks'

const FINANCE: EmployeeItem = {
  employee_id: 'finance',
  display_name: '财务专员',
  title: '报销结算专员',
  node: 'finance_employee',
  handoff_targets: [],
  description: '负责报销单初审',
  avatar: 'finance',
  status: 'busy',
  capabilities: [
    // ⚠️ 2026-12-07 切片 2 · 2e-3: 这里**不再**用已删除的演示 server id
    //   （finance_server / hr_server 已随删除清单退场）⇒ 换成中性的夹具 id,
    //   但**"(demo)" 字面量必须留着** —— 它才是这条用例要考的东西。
    { server_id: 'demo_server', name: '演示业务系统 (demo)', risk: 'DESTRUCTIVE' },
    { server_id: 'partner_server', name: '演示协作系统', risk: 'EXTERNAL' },
  ],
  duties: [],
  work_state: 'running',
} as unknown as EmployeeItem

const SALES: EmployeeItem = {
  employee_id: 'sales',
  display_name: '销售助理',
  title: '销售助理',
  node: 'sales_employee',
  handoff_targets: [],
  description: '跟进客户线索',
  avatar: 'sales',
  status: 'idle',
  capabilities: [],
  duties: [],
  work_state: 'idle',
} as unknown as EmployeeItem

beforeEach(() => {
  useWorkforceStore.setState({
    employees: [FINANCE, SALES],
    loadingRoster: false,
    rosterError: null,
  })
  useNavigationStore.setState({ pendingView: null, pendingEmployeeId: null })
})

describe('能力 chip: 演示标记走 DemoBadge, 颜色中性 (设计 P0-11)', () => {
  it('⭐⭐⭐ chip 里**没有** "(demo)" 字面量', () => {
    render(<EmployeesRoster />)
    const chips = [...document.querySelectorAll('.roster-cap-chip')]
    expect(chips.length, '一条能力 chip 都没有渲染').toBeGreaterThan(0)
    for (const chip of chips) {
      expect(chip.textContent ?? '', 'chip 里还留着 "(demo)" ⇒ 演示标记被当成了普通文本').not.toContain(
        '(demo)',
      )
    }
  })

  it('⭐⭐⭐ 演示能力挂 DemoBadge (R-8: 演示数据必须带角标)', () => {
    render(<EmployeesRoster />)
    const chip = [...document.querySelectorAll('.roster-cap-chip')].find((el) =>
      (el.textContent ?? '').includes('演示业务系统'),
    )
    expect(chip, '没找到「演示业务系统」那条能力 chip').toBeTruthy()
    expect(
      chip?.querySelector('[data-testid="demo-badge"]'),
      '演示能力没有挂 DemoBadge ⇒ 演示数据会被当成真数据',
    ).toBeTruthy()
  })

  it('⭐⭐⭐ chip 的文字色**统一中性** (不再按 risk 档染色)', () => {
    render(<EmployeesRoster />)
    const chips = [...document.querySelectorAll('.roster-cap-chip')] as HTMLElement[]
    for (const chip of chips) {
      const inline = chip.getAttribute('style') ?? ''
      expect(
        inline,
        'chip 上还有内联颜色 ⇒ 风险档又在用颜色说话 (橙红=坏掉的误读)',
      ).not.toMatch(/color\s*:/)
    }
    // 风险档信息没丢: 仍在 title 里
    const demoChip = chips.find((el) => (el.textContent ?? '').includes('演示业务系统'))
    expect(demoChip?.getAttribute('title') ?? '').toContain('风险档')
  })
})

describe('名册页头汇总条 (设计 P1-9)', () => {
  it('⭐⭐⭐ 页头有「N 人在册 · …」', () => {
    render(<EmployeesRoster />)
    const summary = screen.getByTestId('roster-summary')
    expect(summary.textContent ?? '').toContain('2 人在册')
    expect(summary.textContent ?? '').toContain('执行中')
    expect(summary.textContent ?? '').toContain('等审批')
  })

  it('⭐⭐ 状态分布**只数说得清的人** (取不到 ≠ 没有 ⇒ 整段不显示)', () => {
    // 一个 work_state 都没有 (老后端 / 降级) ⇒ 不许写「0 执行中」
    useWorkforceStore.setState({
      employees: [
        { ...FINANCE, work_state: undefined },
        { ...SALES, work_state: undefined },
      ] as any,
      loadingRoster: false,
      rosterError: null,
    })
    render(<EmployeesRoster />)
    const summary = screen.getByTestId('roster-summary')
    expect(summary.textContent ?? '').toContain('2 人在册')
    expect(
      summary.textContent ?? '',
      '状态分布整段消失了但写成了 0 ⇒ 把"算不出来"说成了"没有"',
    ).not.toContain('执行中')
  })
})
