/**
 * ============================================================
 * officeHudZeroState.test.tsx — 办公室公告板「零状态不得读作告警」
 * ============================================================
 *
 * ⭐⭐ 对应 PRD F-09 (2026-11-19 批次 UX-v2):
 *   「0 人在执行 / 0 人等审批 / 0 人排队」不该看起来像在报警。
 *
 *   证据 (设计侧实测 `w2-office.png`): 办公室状态条整条套着**琥珀底色**
 *   (米色 #F3EEE4 + 木框 #B99C72), 而条内三个计数全是 **0** ⇒ 零值像告警。
 *
 * ⭐ 本文件守两件事:
 *   1. **零值不带语义色** (F-09-b): 语义色只在**有值**时挂上
 *      (`office-hud-item-active`), 零值走中性色。
 *   2. **状态条本身不用语义色** (F-09-a): 底色/框色都是中性面,
 *      不与 --warning / --danger 的色值重合。
 *
 * ⚠️ 断言落在**渲染结果**与**样式层原文**上, 不扫组件源码 ——
 *   扫源码只能证明"某行字面量还在", 证明不了"界面上真的是这样"。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import VirtualOffice from '../src/components/VirtualOffice'
import { useOfficeStore } from '../src/stores/office'
import type { OfficeEmployee } from '../src/api/office'

const OFFICE_CSS = readFileSync(
  join(__dirname, '..', 'src', 'styles', 'office.css'),
  'utf8',
)

function emp(overrides: Partial<OfficeEmployee> = {}): OfficeEmployee {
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
    ...overrides,
  } as OfficeEmployee
}

async function renderOffice(employees: OfficeEmployee[]) {
  const api = await import('../src/api/office')
  vi.spyOn(api, 'listOffice').mockResolvedValue({
    employees,
    degraded: false,
    last_action_available: true,
    work_states: [],
  })
  render(<VirtualOffice />)
  await waitFor(() => {
    expect(screen.getByTestId('office-hud')).toBeTruthy()
  })
}

beforeEach(() => {
  useOfficeStore.setState({
    employees: [],
    loading: false,
    error: null,
    degraded: false,
    lastUpdatedAt: null,
    selectedEmployeeId: null,
    detail: null,
    loadingDetail: false,
    detailError: null,
  })
  vi.restoreAllMocks()
})

afterEach(() => {
  useOfficeStore.getState().stopPolling()
  vi.restoreAllMocks()
})

describe('⭐⭐ 零值不带语义色 (F-09-b)', () => {
  it('⭐⭐ 三个计数全是 0 时, 公告板上**没有任何**语义色激活类', async () => {
    await renderOffice([emp({ work_state: 'idle' })])

    const hud = screen.getByTestId('office-hud')
    expect(hud.textContent).toContain('0 人在执行')
    expect(hud.textContent).toContain('0 人等审批')
    expect(hud.textContent).toContain('0 人排队')

    expect(
      hud.querySelectorAll('.office-hud-item-active').length,
      '零值却挂了语义色激活类 ⇒ 「0 人等审批」读起来像在报警',
    ).toBe(0)
  })

  it('⭐⭐ 有值时, 对应计数项才带语义色激活类', async () => {
    await renderOffice([
      emp({ employee_id: 'a', work_state: 'running' }),
      emp({ employee_id: 'b', work_state: 'awaiting_approval' }),
    ])

    const hud = screen.getByTestId('office-hud')
    const running = hud.querySelector('.office-hud-item-running')
    const pending = hud.querySelector('.office-hud-item-pending')
    expect(running?.className).toContain('office-hud-item-active')
    expect(pending?.className).toContain('office-hud-item-active')
  })

  it('⭐ 零值项与有值项**分别**判 (不是"整条都亮"或"整条都不亮")', async () => {
    await renderOffice([
      emp({ employee_id: 'a', work_state: 'running' }),
      emp({ employee_id: 'b', work_state: 'idle' }),
    ])

    const hud = screen.getByTestId('office-hud')
    expect(hud.querySelector('.office-hud-item-running')?.className).toContain(
      'office-hud-item-active',
    )
    // 等审批是 0 ⇒ 不亮
    expect(hud.querySelector('.office-hud-item-pending')?.className).not.toContain(
      'office-hud-item-active',
    )
  })
})

describe('⭐⭐ 状态条本身不用语义色 (F-09-a)', () => {
  it('⭐⭐ 公告板的底色与框色是**中性面**, 不是语义色', () => {
    // 底色/框色只允许中性 token
    const block = OFFICE_CSS.match(/\.office-hud \{([^{}]*)\}/)
    expect(block, 'office.css 里找不到 .office-hud 规则').toBeTruthy()
    const decls = block![1]
    expect(decls).toContain('background: var(--bg-canvas)')
    expect(decls).toContain('border: 1px solid var(--border-default)')
    // 语义色一个都不许出现在这条带子上
    for (const semantic of ['--warning', '--danger', '--success', '--info']) {
      expect(
        decls.includes(semantic),
        `公告板用了语义色 ${semantic} ⇒ 零状态读作告警`,
      ).toBe(false)
    }
  })

  it('⭐ 语义色只挂在**有值**的计数项上 (样式层的分界)', () => {
    // 默认档不带语义色
    const pendingBase = OFFICE_CSS.match(
      /\.office-hud-item-pending \.office-hud-value \{([^{}]*)\}/,
    )
    expect(pendingBase, '找不到 .office-hud-item-pending .office-hud-value 规则').toBeTruthy()
    expect(pendingBase![1]).not.toContain('--warning')

    // 有值档才带
    const pendingActive = OFFICE_CSS.match(
      /\.office-hud-item-pending\.office-hud-item-active \.office-hud-value \{([^{}]*)\}/,
    )
    expect(pendingActive, '找不到"有值才带语义色"的规则').toBeTruthy()
    expect(pendingActive![1]).toContain('--warning')
  })
})
