/**
 * ============================================================
 * AutonomyPanel.test.tsx — 「自主运行」面板守卫
 *   (Super-agent 批次 6 + 2026-11-19 批次 UX-v4 · PRD B-01 + 后端批次 B3)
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
 *   V6  ⭐⭐ **漏斗只画真漏斗** —— ⚠️ **本条在后端批次 B3 后改写**:
 *       B3 之前 `task_created` 与 `llm_accepted` 是同一个 COUNT ⇒ 不许画两级;
 *       B3 之后(commit de4c89a)两者**不再是同一个数** ⇒ 必须画真漏斗,
 *       差值 = 新增桶 `task_create_failed` ⇒ 且「同数」说明必须**消失**
 *       (它在 B3 之后是错的)。
 *   V7  **前置不满足要讲清楚** —— patrol.blockers 原文必须出现在面板上。
 *
 * ⭐⭐⭐ V10~V13 是后端批次 B3 契约同步补的守卫:
 *   V10 **预筛通过率可以画了** —— B3 修掉了 `prefilter_rejected` 的重复计数
 *       ⇒ 通过率可信; 分母为 0 时不许显示 0%。
 *   V11 **投机只读预跑可用性** —— usable=false 必须说「跑不出东西」,
 *       不得显示成「投机一切正常」; blocked_reason 原文可见。
 *   V12 **未知 ≠ 不可用** —— usable=null / 段缺失 / 段降级 三态必须分开。
 *   V13 **缺桶 = 未知** —— B3 未合并的后端不返回新桶 ⇒ 显示「—」不是 0,
 *       且不许说「都建出任务了」(那时还没法对账)。
 */

import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import AutonomyPanel from '../src/components/AutonomyPanel'
import AutonomySwitches from '../src/components/AutonomySwitches'
import * as api from '../src/api/autonomy'
import type { AutonomySnapshot } from '../src/api/autonomy'

/**
 * ⭐ 夹具写的是 **B3 口径**（后端 commit de4c89a）。
 *
 * ⚠️ 旧夹具把 `llm_accepted` 与 `task_created` 写成同数 —— 那是**旧口径**的写照;
 *   夹具不连后端 ⇒ 后端改了它不会红 ⇒ 不改就等于在固化"这俩同数"。
 *   现在三个数必须自洽（后端恒等式）:
 *     ① received 10 = prefilter_rejected 4 + prefilter_passed 6
 *     ② prefilter_passed 6 = llm_pending 1 + llm_accepted 3 + llm_rejected 1 + skipped_other 1
 *     ③ llm_accepted 3 = task_created 2 + task_create_failed 1
 */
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
      llm_pending: 1,
      llm_rejected: 1,
      task_created: 2,
      task_create_failed: 1,
      skipped_other: 1,
      skipped: 6,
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
    read_policy: {
      employee_ids: ['it_support'],
      usable: false,
      allowed_tools: [],
      blocked_reason:
        '员工 it_support 名下没有 READ 档 MCP server(现有: workspace_server(WRITE)、shell_server(DESTRUCTIVE)) ⇒ 投机只读预跑拿到的每个工具都会被投机 READ 闸 DENY, 跑不出结果',
      risk_counts: {
        it_support: { READ: 0, WRITE: 1, EXTERNAL: 0, DESTRUCTIVE: 1 },
      },
      servers: [
        { employee_id: 'it_support', id: 'workspace_server', risk: 'WRITE' },
        { employee_id: 'it_support', id: 'shell_server', risk: 'DESTRUCTIVE' },
      ],
      degraded: false,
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
    // ⚠️ 断言**限定在投机段**: 触发段另有「预筛通过率 60.0%」(B3 新增),
    //    全页扫 '0.0%' 会命中 "60.0%" 的子串 ⇒ 那是别的数, 不是判据命中率。
    expect(screen.getByTestId('autonomy-speculative').textContent).not.toContain('0.0%')
    expect(container.textContent).toContain('未知')
  })

  it('V6 ⭐⭐ 硬约束②(B3 改写): 画**真漏斗** —— 采纳 → 建成, 差额 = 建任务失败', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel')).toBeTruthy()
    })
    // ⭐ B3 之后「建成任务」「建任务失败」各自成格（此前"同数"时不能画）
    expect(screen.getByTestId('autonomy-funnel-value-task_created').textContent).toBe('2')
    expect(screen.getByTestId('autonomy-funnel-value-task_create_failed').textContent).toBe('1')
    // 真漏斗块: 二筛采纳 3 → 建成任务 2, 差额 1 条
    expect(screen.getByTestId('autonomy-funnel-flow-accepted').textContent).toBe('3')
    expect(screen.getByTestId('autonomy-funnel-flow-created').textContent).toBe('2')
    expect(screen.getByTestId('autonomy-funnel-flow-note').textContent).toContain('差额 1')
    expect(screen.getByTestId('autonomy-funnel-flow-note').textContent).toContain('建任务失败 1')
    // ⚠️⚠️ 「同数」说明在 B3 之后是**错的** ⇒ 必须消失
    expect(screen.queryByTestId('autonomy-funnel-same-count-note')).toBeNull()
    expect(screen.getByTestId('autonomy-funnel-section').textContent).not.toContain('同数')
    // 漏斗区是**平铺**的等宽格子, 没有任何按层级递减渲染的元素
    const funnel = screen.getByTestId('autonomy-funnel')
    expect(funnel.querySelectorAll('[data-funnel-level]').length).toBe(0)
    expect(funnel.querySelectorAll('[data-funnel-cell]').length).toBe(9)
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

  // ================================================================
  // 2026-11-19 后端批次 B3 契约同步
  // ================================================================

  it('V10 ⭐ B3: 预筛通过率可以画了（prefilter_rejected 不再重复计数）', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel-pass-rate')).toBeTruthy()
    })
    // 6 / 10 = 60.0%
    expect(screen.getByTestId('autonomy-funnel-pass-rate').textContent).toContain('60.0%')
    // ⚠️ 派生值必须标注来源, 别让第二个人重推
    expect(screen.getByTestId('autonomy-funnel-pass-rate').textContent).toContain('前端派生')
  })

  it('V10b ⭐ B3: 分母为 0 ⇒ 通过率显示「—」, 不是 0%', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      trigger: {
        degraded: false,
        funnel: {
          ...snapshot.trigger.funnel,
          received: 0,
          prefilter_passed: 0,
          prefilter_rejected: 0,
        },
      },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel-pass-rate')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-funnel-pass-rate').textContent).toContain('—')
    expect(screen.getByTestId('autonomy-funnel-pass-rate').textContent).not.toContain('0.0%')
    expect(screen.getByTestId('autonomy-funnel-pass-rate').textContent).toContain('分母为 0')
  })

  it('V11 ⭐ B3: usable=false ⇒ 明说「跑不出东西」, 不得显示成「一切正常」', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue(snapshot)
    const { container } = render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-spec-readpolicy')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-spec-readpolicy-title').textContent).toContain(
      '投机在跑，但它没有只读工具，跑不出东西',
    )
    expect(screen.getByTestId('autonomy-spec-readpolicy-status').textContent).toBe('跑不出东西')
    // allowed_tools=[] ⇒ "确定没有", 不是 "未知"
    expect(screen.getByTestId('autonomy-spec-readpolicy-tools').textContent).toBe('确定没有')
    // blocked_reason 是后端人话原文, 直接展示
    expect(screen.getByTestId('autonomy-spec-readpolicy-blocked-reason').textContent).toContain(
      '没有 READ 档 MCP server',
    )
    // 事实表: 员工 × 风险档
    expect(screen.getByTestId('autonomy-spec-readpolicy-facts-it_support').textContent).toContain(
      'it_support',
    )
    // ⚠️ 不许出现"一切正常"这类反向断言
    expect(container.textContent).not.toContain('一切正常')
  })

  it('V12 ⭐ B3: usable=null / 段缺失 / 段降级 —— 三态必须分开', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      speculative: {
        ...snapshot.speculative,
        read_policy: { ...snapshot.speculative.read_policy!, usable: null },
      },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-spec-readpolicy-status')).toBeTruthy()
    })
    // unknown = 未知, **不是**「跑不出东西」(那是"读到了且为否")
    expect(screen.getByTestId('autonomy-spec-readpolicy-status').textContent).toBe('未知')
    expect(screen.getByTestId('autonomy-spec-readpolicy-status').textContent).not.toContain(
      '跑不出东西',
    )
  })

  it('V12b ⭐ B3: 整段缺失(旧后端) ⇒ 未知, 不是不可用', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      speculative: { ...snapshot.speculative, read_policy: undefined },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-spec-readpolicy-status')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-spec-readpolicy-status').textContent).toBe('未知')
    expect(screen.getByTestId('autonomy-spec-readpolicy-reason').textContent).toContain(
      '后端未返回只读预跑诊断',
    )
  })

  it('V12c ⭐ B3: 该段降级 ⇒ 显示「取不到」, 不显示「跑不出东西」', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      speculative: {
        ...snapshot.speculative,
        read_policy: { ...snapshot.speculative.read_policy!, degraded: true, usable: null },
      },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-spec-readpolicy-status')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-spec-readpolicy-status').textContent).toBe('取不到')
  })

  it('V13 ⭐ B3: 缺桶 = 未知 ⇒ 显示「—」不是 0, 且不许说「都建出任务了」', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      trigger: {
        degraded: false,
        funnel: {
          ...snapshot.trigger.funnel,
          // 旧后端(B3 未合并): 没有 task_create_failed / skipped_other
          task_create_failed: undefined,
          skipped_other: undefined,
        },
      },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel-value-task_create_failed')).toBeTruthy()
    })
    // 缺桶 ⇒ 未知 ⇒ 「—」, 绝不写 0
    expect(screen.getByTestId('autonomy-funnel-value-task_create_failed').textContent).toBe('—')
    expect(screen.getByTestId('autonomy-funnel-value-skipped_other').textContent).toBe('—')
    // 没有建任务失败桶 ⇒ **不能**对账, 更不能说"都建出任务了"
    expect(screen.getByTestId('autonomy-funnel-flow-unknown').textContent).toContain('口径未更新')
    expect(screen.getByTestId('autonomy-funnel-section').textContent).not.toContain(
      '都建出任务了',
    )
  })

  it('V14 ⭐ B3: 差额与后端桶不一致 ⇒ 必须报数据异常, 不能悄悄抹平', async () => {
    vi.spyOn(api, 'getAutonomySnapshot').mockResolvedValue({
      ...snapshot,
      trigger: {
        degraded: false,
        funnel: { ...snapshot.trigger.funnel, llm_accepted: 5, task_create_failed: 1 },
      },
    })
    render(<AutonomyPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('autonomy-funnel-flow-anomaly')).toBeTruthy()
    })
    expect(screen.getByTestId('autonomy-funnel-flow-anomaly').textContent).toContain('不一致')
  })
})

describe('AutonomySwitches', () => {
  it('V4: 渲染开关并切换触发 PUT', async () => {
    const getSpy = vi.spyOn(api, 'getSettings').mockResolvedValue({
      switches: [
        { key: 'super_agent.watchdog', value: false, description: '任务看门狗' },
        { key: 'super_agent.trigger', value: true, description: 'Trigger 过滤' },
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
