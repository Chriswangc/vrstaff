/**
 * AutonomyPanel.test.tsx — 「自主运行」面板守卫（Super-agent 批次 6）
 *
 * 守的不变量:
 *  V1  面板渲染三块: 漏斗(带语义键格子) / Watchdog 事件流 / 投机任务表。
 *  V2  降级说真话: 源 degraded=true 时该块显示「取不到」形态(空数组),
 *      不把空数据渲染成"没有事件/漏斗全零"(「取不到」≠「没有」)。
 *  V3  无数据显示空态而非演示数据 —— 演示档纪律: 本面板是真实 API,
 *      不允许出现 DemoBadge(那是在宣称"这是演示数据", 撒谎)。
 *  V4  AutonomySwitches: 渲染开关清单并暴露切换回调(PUT 触发)。
 */

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import AutonomyPanel from '../src/components/AutonomyPanel'
import AutonomySwitches from '../src/components/AutonomySwitches'
import * as api from '../src/api/autonomy'
import type { AutonomySnapshot } from '../src/api/autonomy'

const snapshot: AutonomySnapshot = {
  watchdog: {
    degraded: false,
    events: [
      {
        task_id: 'task_abc',
        from_status: 'EXECUTING',
        to_status: 'FAILED',
        reason: '执行停滞超 900s, 判失败并新建重试子任务',
        created_at: '2026-11-02T03:04:05+00:00',
        title: '修打印机',
        source: 'manual',
      },
    ],
  },
  trigger: {
    degraded: false,
    funnel: {
      received: 10,
      prefilter_passed: 6,
      prefilter_rejected: 4,
      llm_accepted: 3,
      llm_pending: 3,
      llm_rejected: 3,
      task_created: 3,
      skipped: 7,
    },
  },
  speculative: {
    degraded: false,
    tasks: [
      {
        task_id: 'task_spec1',
        title: '[投机] 打印服务器连不上',
        status: 'PENDING',
        employee_id: 'it_support',
        conversation_id: 'c1',
        created_at: '2026-11-02T03:00:00+00:00',
        is_active: true,
      },
    ],
  },
  switches: {
    degraded: false,
    values: { 'super_agent.watchdog': true, 'super_agent.trigger': false },
  },
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('AutonomyPanel', () => {
  it('V1: 渲染漏斗语义键格子 + watchdog 事件 + 投机任务', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel-value-received').textContent).toBe('10')
    })
    expect(screen.getByTestId('autonomy-funnel-value-prefilter_rejected').textContent).toBe('4')
    expect(screen.getByTestId('autonomy-funnel-value-task_created').textContent).toBe('3')
    // watchdog 事件带判罚原因进入日志面板
    await waitFor(() => {
      expect(screen.getByText(/执行停滞超 900s/)).toBeTruthy()
    })
    // 投机任务表出现标题
    expect(screen.getByText('[投机] 打印服务器连不上')).toBeTruthy()
  })

  it('V2: 源 degraded 时显示取不到, 不渲染假零', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      watchdog: { degraded: true, events: [] },
      trigger: { degraded: true, funnel: undefined as never },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-watchdog-empty')).toBeTruthy()
    })
    // 漏斗数值显示 "—" 而不是 0
    expect(screen.getByTestId('autonomy-funnel-value-received').textContent).toBe('—')
  })

  it('V3: 面板不携带 DemoBadge(真实数据, 不是演示档)', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    const { container } = render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel')).toBeTruthy()
    })
    expect(container.querySelector('[data-testid="demo-badge"]')).toBeNull()
  })
})

describe('AutonomySwitches', () => {
  it('V4: 渲染开关并切换触发 PUT', async () => {
    const getSpy = vi.spyOn(api, 'getSettings').mockResolvedValue({
      switches: [
        { key: 'super_agent.watchdog', value: false, description: '任务看门狗' },
        { key: 'super_agent.speculative', value: true, description: '投机执行' },
      ],
      cache_ttl_seconds: 5,
    })
    const putSpy = vi.spyOn(api, 'putSetting').mockResolvedValue({
      key: 'super_agent.watchdog',
      value: true,
    })
    render(<AutonomySwitches />)
    await waitFor(() => {
      expect(getSpy).toHaveBeenCalled()
    })
    const switches = screen.getAllByRole('switch')
    expect(switches.length).toBe(2)
    fireEvent.click(switches[0])
    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith('super_agent.watchdog', true)
    })
  })
})
