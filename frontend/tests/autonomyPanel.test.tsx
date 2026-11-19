/**
 * ============================================================
 * AutonomyPanel.test.tsx — 「自主运行」面板守卫
 *   (Super-agent 批次 6 + 2026-11-19 批次 UX-v4 · PRD B-01)
 * ============================================================
 *
 * 守的不变量:
 *  V1  面板渲染三块: 漏斗(带语义键格子) / Watchdog 事件流 / 投机任务表。
 *  V2  降级说真话: 源 degraded=true 时该块显示「取不到」形态(空数组),
 *      不把空数据渲染成"没有事件/漏斗全零"(「取不到」≠「没有」)。
 *  V3  无数据显示空态而非演示数据 —— 演示档纪律: 本面板是真实 API,
 *      不允许出现 DemoBadge(那是在宣称"这是演示数据", 撒谎)。
 *  V4  AutonomySwitches: 渲染开关清单并暴露切换回调(PUT 触发)。
 *
 * ⭐⭐⭐ V5~V7 是 2026-11-19 批次 UX-v4 补的**三条硬约束**
 *   (PRD B-01 / AI 规约 §5, AI 应用工程师实测结论):
 *   V5  **未知 ≠ 0** —— 投机结果的引用数恒为 null(交付链未实现)
 *       ⇒ 面板显示「未知」。显示 0 就是谎报。
 *   V6  **不许画成两级漏斗** —— task_created 与 llm_accepted 是同一个
 *       COUNT ⇒ 「建成任务」不得有独立漏斗格, 且「同数」说明必须可见。
 *   V7  **前置不满足要讲清楚** —— patrol.blockers 原文必须出现在面板上。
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
    counters: {
      created_total: 1,
      judge_hit: 1,
      judge_miss: 1,
      judge_hit_rate: 0.5,
    },
    delivery: {
      implemented: false,
      referenced_count: null,
      note: '投机结果的交付链尚未实现 ⇒ 引用数未知(不是 0)',
    },
  },
  switches: {
    degraded: false,
    values: { 'super_agent.watchdog': true, 'super_agent.trigger': false },
  },
  patrol: {
    scheduler_enabled: false,
    loop_alive: false,
    running: false,
    last_patrol_at: null,
    last_patrol_produced: null,
    last_patrol_detail: {},
    switches_on: ['super_agent.speculative'],
    blockers: [
      '巡检未运行: super-agent 机制的共同前置是「巡检在跑」（TASK_SCHEDULER_ENABLED 未开或调度协程未运行）⇒ 已开启的机制不会生效',
    ],
    degraded: false,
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
    expect(screen.getByTestId('autonomy-funnel-value-llm_accepted').textContent).toBe('3')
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

  // ================================================================
  // 2026-11-19 批次 UX-v4 · PRD B-01 三条硬约束
  // ================================================================

  it('V5 ⭐ 硬约束①: 引用数恒 null ⇒ 显示「未知」, 绝不显示 0', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    const { container } = render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-spec-referenced-count')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-spec-referenced-count').textContent).toBe('未知')
    // ⚠️ 「0 次」不许出现 —— 显示 0 就是谎报 (真值是"没算出来")
    expect(container.textContent).not.toContain('0 次')
    // 交付链未实现的说明文案来自后端, 原文展示
    expect(screen.getByTestId('autonomy-spec-delivery-state').textContent).toContain('暂不交付')
    expect(screen.getByTestId('autonomy-spec-delivery-note').textContent).toContain('交付链尚未实现')
  })

  it('V5b ⭐ 硬约束①: 判据命中率 null ⇒ 显示「未知」, 绝不显示 0%', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      speculative: {
        ...snapshot.speculative,
        counters: { created_total: 0, judge_hit: 0, judge_miss: 0, judge_hit_rate: null },
      },
    })
    const { container } = render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-spec-hit-rate')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-spec-hit-rate').textContent).toBe('未知')
    expect(container.textContent).not.toContain('0.0%')
  })

  it('V6 ⭐ 硬约束②: 不画两级漏斗 ——「建成任务」无独立格, 同数说明可见', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel')).toBeTruthy()
    })
    // ⚠️ task_created 与 llm_accepted 是同一个 COUNT ⇒ 不得单列一格
    expect(screen.queryByTestId('autonomy-funnel-task_created')).toBeNull()
    expect(screen.queryByTestId('autonomy-funnel-value-task_created')).toBeNull()
    // 「同数」说明必须可见 (合并格里有同一个值)
    const note = screen.getByTestId('autonomy-funnel-same-count-note')
    expect(note.textContent).toContain('同数')
    expect(note.textContent).toContain('3')
    // 漏斗区是**平铺**的等宽格子, 没有任何按层级递减渲染的元素
    const funnel = screen.getByTestId('autonomy-funnel')
    expect(funnel.querySelectorAll('[data-funnel-level]').length).toBe(0)
    expect(funnel.querySelectorAll('[data-funnel-cell]').length).toBe(6)
  })

  it('V7 ⭐ 硬约束③: patrol.blockers 原文出现在面板上', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-patrol-blockers')).toBeTruthy()
    })
    // 原文渲染 (后端已写成人话, 前端不另写一句)
    expect(screen.getByTestId('autonomy-blocker-0').textContent).toContain('TASK_SCHEDULER_ENABLED')
    // 巡检没在跑这件事本身也要说出来
    expect(screen.getByTestId('autonomy-patrol-running').textContent).toBe('巡检没在跑')
    expect(screen.getByTestId('autonomy-patrol-scheduler').textContent).toBe('关')
    // 「从未巡检」而不是「巡检了但没产出」
    expect(screen.getByTestId('autonomy-patrol-last-at').textContent).toBe('从未巡检')
    expect(screen.getByTestId('autonomy-patrol-produced').textContent).toBe('未知')
  })

  it('V8: 巡检源降级 ⇒ 布尔字段显示「取不到」, 不显示「没在跑」', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      patrol: {
        scheduler_enabled: null,
        loop_alive: null,
        running: null,
        last_patrol_at: null,
        last_patrol_produced: null,
        last_patrol_detail: {},
        switches_on: [],
        blockers: [],
        degraded: true,
      },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-patrol-running')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-patrol-running').textContent).toBe('取不到')
    expect(screen.getByTestId('autonomy-patrol-scheduler').textContent).toBe('取不到')
    // 降级 ⇒ 没有 blockers 可显示 (不能编一条)
    expect(screen.queryByTestId('autonomy-patrol-blockers')).toBeNull()
  })

  it('V9: 开关源降级 ⇒ 显示「取不到」, 不显示「关」', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      switches: { degraded: true, values: undefined },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-switch-super_agent.watchdog')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-switch-super_agent.watchdog').textContent).toContain('取不到')
    expect(screen.getByTestId('autonomy-switch-super_agent.watchdog').textContent).not.toContain('关')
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
