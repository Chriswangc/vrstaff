/**
 * ============================================================
 * recentRunsPanel.test.tsx — 「最近运行」列表的守卫 (设计 P2-5 · 2026-11-23)
 * ============================================================
 *
 * ⭐ 这个面板解决的是一个**很贵**的误会:
 *   后端 `/api/traces/recent` 读不出来时返回 `{traces: [], degraded: true}` ——
 *   而「这段时间一次都没跑过」也是 `traces: []` ⇒ 两个状态在数据上**完全一样**。
 *   ⇒ 界面一旦把降级渲染成空列表, 就是把一次 SQLite 故障说成「公司今天没跑过」。
 *   ⇒ 本文件守的就是这四态**互不相同**。
 *
 * ⭐ 断言纪律:
 *   · 钉**效果** (界面上出现了什么 / 没出现什么), 不钉"渲染了哪个组件";
 *   · 关键格都是**负向**断言: "取不到时**不许**出现'一次都没跑过'" ——
 *     只断言"错误文案出现了"钉不住后果 (措辞变了就假绿)。
 *   · 色板断言走**语义色的 token 值** (var(--danger) / var(--success)),
 *     不写死 hex —— 写死就是第二份真相源。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'

/**
 * ⭐ 只替身 HTTP 客户端, **不**替身 api/traces ——
 *   这样 limit 的夹紧逻辑跑的是**真代码** (它正是本批要守的东西之一)。
 */
const requestMock = vi.hoisted(() => vi.fn())

vi.mock('../src/api/client', () => ({
  request: requestMock,
}))

const tracesApi = await import('../src/api/traces')
const RecentRunsPanel = (await import('../src/components/RecentRunsPanel')).default

type RecentTraceRow = import('../src/api/traces').RecentTraceRow

/** 造一行运行摘要 (形状照抄后端 /api/traces/recent 的元素)。 */
function row(over: Partial<RecentTraceRow> = {}): RecentTraceRow {
  return {
    run_id: 'run_ok',
    thread_id: null,
    started_at: '2026-11-23 01:00:00',
    created_at: '2026-11-23 01:00:03',
    span_count: 4,
    node_ms: 100,
    tool_ms: 50,
    llm_ms: 1200,
    errors: 0,
    tokens_in: 10,
    tokens_out: 20,
    llm_calls_exact: 1,
    llm_calls_estimated: 0,
    duration_ms: 3000,
    status: 'ok',
    ...over,
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

// ============================================================
// 1. api 层: limit 必须夹在 1..100 (前端不许传 0 / 负数)
// ============================================================

describe('api/traces · getRecentTraces 的 limit', () => {
  beforeEach(() => {
    requestMock.mockReset()
    requestMock.mockResolvedValue({ traces: [], degraded: false })
  })

  it('⭐⭐⭐ limit=0 → 夹成 1 (0 会拉回**空**列表 ⇒ 界面会说"一次都没跑过")', async () => {
    await tracesApi.getRecentTraces(0)
    expect(requestMock).toHaveBeenCalledWith('/traces/recent?limit=1')
  })

  it('⭐⭐⭐ limit 是负数 → 夹成 1 (SQLite 的 LIMIT -1 = **不限制** ⇒ 一次拉全表)', async () => {
    await tracesApi.getRecentTraces(-5)
    expect(requestMock).toHaveBeenCalledWith('/traces/recent?limit=1')
  })

  it('⭐⭐ limit 超上限 → 夹到 100 (与后端 1..100 同口径)', async () => {
    await tracesApi.getRecentTraces(500)
    expect(requestMock).toHaveBeenCalledWith('/traces/recent?limit=100')
  })

  it('⭐⭐ 不传 limit → 默认 20 (与后端端点默认值一致)', async () => {
    await tracesApi.getRecentTraces()
    expect(requestMock).toHaveBeenCalledWith('/traces/recent?limit=20')
  })
})

// ============================================================
// 2. 组件层: 四态 + 状态色
// ============================================================

describe('RecentRunsPanel · 四态 (加载 / 错误 / 降级 / 真空)', () => {
  /** 装上替身 (返回类型由 vi.spyOn 推断, 别手写类型 —— 写不出 MockInstance 的正确泛型)。 */
  const mockRecentTraces = () => vi.spyOn(tracesApi, 'getRecentTraces')

  it('⭐⭐⭐ 降级(degraded=true) ⇒ 显示「取不到」, **不是**空列表', async () => {
    const spy = mockRecentTraces()
    spy.mockResolvedValue({ traces: [], degraded: true })
    render(<RecentRunsPanel />)

    await waitFor(() => expect(screen.getByTestId('recent-runs-degraded')).toBeTruthy())
    // 「取不到」必须**说出来** (用户要能分清"没跑过"与"没取到")
    expect(screen.getByText('取不到')).toBeTruthy()
    // ⭐⭐ 关键格: 绝不许出现"一次都没跑过" —— 那是把一次故障说成"没有"
    expect(screen.queryByText('这段时间一次都没跑过')).toBeFalsy()
    expect(screen.queryByTestId('recent-runs-empty')).toBeFalsy()
  })

  it('⭐⭐⭐ 真的没跑过(traces=[]) ⇒ 显示「这段时间一次都没跑过」, 且**不**挂「取不到」', async () => {
    const spy = mockRecentTraces()
    spy.mockResolvedValue({ traces: [], degraded: false })
    render(<RecentRunsPanel />)

    await waitFor(() => expect(screen.getByText('这段时间一次都没跑过')).toBeTruthy())
    // 真话那一侧也不许被降级话术污染
    expect(screen.queryByText('取不到')).toBeFalsy()
    expect(screen.queryByTestId('recent-runs-degraded')).toBeFalsy()
  })

  it('⭐⭐⭐ 请求失败 ⇒ 显示错误态, 也不许说"一次都没跑过"', async () => {
    const spy = mockRecentTraces()
    spy.mockRejectedValue(new Error('后端 500'))
    render(<RecentRunsPanel />)

    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())
    expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    expect(screen.queryByText('这段时间一次都没跑过')).toBeFalsy()
    expect(screen.queryByText('取不到')).toBeFalsy()
  })

  it('⭐⭐ 加载中 ⇒ 骨架在, 空态文案**不在**', () => {
    // 永远不落地的 Promise ⇒ 停在"还在取"
    const spy = mockRecentTraces()
    spy.mockReturnValue(new Promise(() => {}))
    render(<RecentRunsPanel />)

    expect(screen.getByTestId('recent-runs-loading')).toBeTruthy()
    expect(screen.queryByText('这段时间一次都没跑过')).toBeFalsy()
  })

  it('⭐⭐⭐ status=error ⇒ 该行是危险色; status=ok ⇒ 成功色 (不许混)', async () => {
    const spy = mockRecentTraces()
    spy.mockResolvedValue({
      traces: [
        row({ run_id: 'run_err', status: 'error', errors: 2, duration_ms: 1500 }),
        row({ run_id: 'run_ok', status: 'ok', errors: 0, duration_ms: 800 }),
      ],
      degraded: false,
    })
    render(<RecentRunsPanel />)

    const errCell = await screen.findByTestId('recent-run-status-run_err')
    expect(errCell.getAttribute('data-status')).toBe('error')
    const errTag = errCell.querySelector('.fe-semantic') as HTMLElement
    expect(errTag.style.getPropertyValue('--fe-tone')).toContain('danger')

    const okCell = screen.getByTestId('recent-run-status-run_ok')
    expect(okCell.getAttribute('data-status')).toBe('ok')
    const okTag = okCell.querySelector('.fe-semantic') as HTMLElement
    expect(okTag.style.getPropertyValue('--fe-tone')).toContain('success')
  })

  it('⭐⭐⭐ 有数据 ⇒ 每行给出 run 标识 / 开始时间 / 耗时 / 状态 / 错误数', async () => {
    const spy = mockRecentTraces()
    spy.mockResolvedValue({
      traces: [row({ run_id: 'run_err', status: 'error', errors: 2, duration_ms: 1500 })],
      degraded: false,
    })
    render(<RecentRunsPanel />)

    await screen.findByTestId('recent-run-id-run_err')
    expect(screen.getByTestId('recent-run-id-run_err').textContent).toBe('run_err')
    // ⚠️ 显示的是 started_at (第一条 span 的时间), 不是 created_at (最后一条)
    expect(screen.getByTestId('recent-run-time-run_err').textContent).toBe('2026-11-23 01:00:00')
    // 墙钟耗时 (秒级粒度)
    expect(screen.getByTestId('recent-run-duration-run_err').textContent).toBe('1.5s')
    expect(screen.getByTestId('recent-run-errors-run_err').textContent).toBe('2')
    expect(screen.getByTestId('recent-run-status-run_err').getAttribute('data-status')).toBe('error')
  })
})
