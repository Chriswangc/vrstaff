/**
 * ============================================================
 * officeNameplate.test.tsx — 工位名牌与状态牌合并 (2026-11-19 批次 UX-v3 · 设计 P1-4)
 * ============================================================
 *
 * ⭐⭐ 守的是设计 O-3 / P1-4 的验收: 「状态牌与名牌垂直距离 ≤ 24px」
 *   (此前隔着一整个人像, 实测 ~174px ⇒ 看一个人要来回跳两趟)。
 *
 * ⭐⭐ 为什么断言**结构**而不是距离:
 *   jsdom 没有布局引擎 ⇒ 量不出两个元素的垂直距离 ⇒
 *   "距离 ≤ 24px" 在单测里恒绿 (判据失明)。
 *   ⇒ 这里断言**能保证那个距离的结构**: 状态牌**就在名牌里面**
 *     (同一块牌的两行 ⇒ 间距 = 牌内行距, 天然 ≤ 24px),
 *     并且样式层里状态牌**不再是绝对定位**(绝对定位 = 浮在人像头顶)。
 *   像素级复核交给浏览器级 (Playwright 实测: 距离 = 1px), 见交付报告。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 它断言的是"状态牌在名牌里"与"名牌不重复写岗位"。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render } from '@testing-library/react'
import { cssRuleBody } from './helpers/cssRule'
import OfficeDesk from '../src/components/OfficeDesk'
import type { OfficeEmployee } from '../src/api/office'

const OFFICE_CSS = readFileSync(
  join(__dirname, '..', 'src', 'styles', 'office.css'),
  'utf-8',
)

function employee(over: Partial<OfficeEmployee> = {}): OfficeEmployee {
  return {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '报销结算',
    description: '报销与结算',
    avatar: 'finance',
    work_state: 'running',
    waiting_approval_count: 0,
    active_task_count: 1,
    stats: { active: 1, done_7d: 3, failed_7d: 0 },
    current_task: null,
    last_action: null,
    capabilities: [],
    handoff_targets: [],
    duties: [],
    active_tasks: [],
    actions: [],
    recent_tasks: [],
    degraded: false,
    ...over,
  } as OfficeEmployee
}

describe('工位名牌与状态牌合并成一体 (设计 P1-4 / O-3)', () => {
  it('⭐⭐⭐ 状态牌**在名牌里面** (同一块牌 ⇒ 距离天然 ≤ 24px)', () => {
    const { container } = render(<OfficeDesk employee={employee()} onOpen={() => {}} />)
    const plate = container.querySelector('.office-nameplate')
    expect(plate, '工位没有名牌').toBeTruthy()
    const state = plate?.querySelector('.office-state-line')
    expect(
      state,
      '状态牌不在名牌里 ⇒ 两者仍隔着人像(实测 ~174px)',
    ).toBeTruthy()
    // 状态文字仍在 (颜色不能是唯一通道)
    expect(state?.textContent ?? '').toContain('执行中')
  })

  it('⭐⭐⭐ 样式层里状态牌**不再绝对定位** (绝对定位 = 浮在人像头顶)', () => {
    const body = cssRuleBody(OFFICE_CSS, '.office-state-line')
    expect(body, 'office.css 里没有 .office-state-line 规则').not.toBe('')
    expect(
      body,
      '状态牌还是绝对定位 ⇒ 它仍然浮在人像头顶, 与名牌隔着整个人像',
    ).not.toMatch(/position:\s*absolute/)
  })

  it('⭐⭐ 姓名与岗位**同名时不渲染第二行** (同一句话不写两遍)', () => {
    const { container } = render(
      <OfficeDesk
        employee={employee({ display_name: '财务专员', title: '财务专员' })}
        onOpen={() => {}}
      />,
    )
    const plate = container.querySelector('.office-nameplate')
    expect(plate?.querySelector('.office-nameplate-name')?.textContent).toBe('财务专员')
    expect(
      plate?.querySelector('.office-nameplate-title'),
      '姓名与岗位同名时仍渲染了第二行 ⇒ 同一句话写了两遍',
    ).toBeNull()
  })

  it('⭐⭐ 岗位**不同时**仍然渲染 (信息没丢)', () => {
    const { container } = render(
      <OfficeDesk employee={employee({ display_name: '财务专员', title: '报销结算' })} onOpen={() => {}} />,
    )
    expect(container.querySelector('.office-nameplate-title')?.textContent).toBe('报销结算')
  })
})
