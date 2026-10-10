/**
 * ============================================================
 * 员工工作状态徽标 (EmployeeStatusChip)
 * ============================================================
 *
 * 不变量:
 *   1. status 缺失 → 不渲染 (与名册"status 缺 → 状态灯不渲染, 不猜"同一纪律)
 *   2. busy → 「工作中」+ 呼吸点(.status-dot-live); idle → 「空闲」+ 静态点
 *      (辉光是状态编码: 只有 busy 才带呼吸动画, 空闲必须是哑的)
 *   3. working 覆盖优先于 status 快照 —— 工作台用任务列表实时判定,
 *      刚派的任务要立刻反映, 不等名册轮询
 */

import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import EmployeeStatusChip from '../src/components/EmployeeStatusChip'

describe('EmployeeStatusChip', () => {
  it('status 缺失时不渲染(不猜)', () => {
    const { container } = render(<EmployeeStatusChip />)
    expect(container.querySelector('[data-testid="employee-status-chip"]')).toBeFalsy()
  })

  it('busy 渲染「工作中」并带呼吸点', () => {
    const { getByTestId, container } = render(<EmployeeStatusChip status="busy" />)
    expect(getByTestId('employee-status-chip').textContent).toBe('工作中')
    expect(container.querySelector('.status-dot-live')).toBeTruthy()
  })

  it('idle 渲染「空闲」且是静态点(不得有呼吸动画)', () => {
    const { getByTestId, container } = render(<EmployeeStatusChip status="idle" />)
    expect(getByTestId('employee-status-chip').textContent).toBe('空闲')
    expect(container.querySelector('.status-dot-live')).toBeFalsy()
  })

  it('⭐ working 覆盖优先于 status 快照: busy 快照 + 任务已完成 → 显示空闲', () => {
    const { getByTestId, container } = render(
      <EmployeeStatusChip status="busy" working={false} />,
    )
    expect(getByTestId('employee-status-chip').textContent).toBe('空闲')
    expect(container.querySelector('.status-dot-live')).toBeFalsy()
  })

  it('working 覆盖反向生效: idle 快照 + 有进行中任务 → 显示工作中', () => {
    const { getByTestId } = render(
      <EmployeeStatusChip status="idle" working={true} />,
    )
    expect(getByTestId('employee-status-chip').textContent).toBe('工作中')
  })
})
