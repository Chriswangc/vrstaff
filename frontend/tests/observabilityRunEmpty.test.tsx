/**
 * ============================================================
 * observabilityRunEmpty.test.tsx — 查不到 run 时必须**说一句话**
 * ============================================================
 *
 * ⭐ 守的是 2026-10-29 浏览器级回归抓到的真实缺陷:
 *   后端对**不存在的 run_id** 回的是 200 + 空 spans 列表
 *   (traces.py::trace_detail 只返回 `{"spans": _run_spans(run_id)}`),
 *   前端照着渲染 → 一个**空的代码框** ⇒ 一片空白, 没有任何说明。
 *   ⇒ 用户分不清"这个 run 没有 span" 与 "这个 run 根本不存在"。
 *
 *   这与本项目反复禁止的那一类完全同形:
 *     · 办公室: "降级" ≠ "全员空闲"
 *     · 大盘:   "节点数" 不是被静默降级掉的 0
 *   ⭐ 即"把'算不出来'演成'没有'"。
 *
 * ⚠️ 这里守的是**效果**(空 span 时界面上有一句说明),
 *   不是"渲染了哪个组件" —— 换实现方式不该让守卫变红。
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('../src/api/traces', () => ({
  getTracesSummary: vi.fn(async () => ({
    runs: 0,
    llm_calls: 0,
    llm_calls_exact: 0,
    llm_calls_estimated: 0,
    avg_node_ms: 0,
    avg_llm_ms: 0,
    tokens_in: 0,
    tokens_out: 0,
    errors: 0,
    citation_compliance_rate: null,
    hallucination_citation_rate: null,
  })),
  getTraceRun: vi.fn(async () => ({ run_id: 'x', spans: [] })),
  getLlmCostBreakdown: vi.fn(async () => ({})),
  // ⭐ 2026-11-23 批次 P2-5: 观测页新增「最近运行」列表 —— 替身必须带上它,
  //   否则组件里的调用变成 undefined, 面板会掉进"取不到"分支。
  getRecentTraces: vi.fn(async () => ({ traces: [], degraded: false })),
}))

import { getTraceRun } from '../src/api/traces'

const ObservabilityPage = (await import('../src/components/pages/ObservabilityPage')).default

beforeEach(() => {
  vi.mocked(getTraceRun).mockClear()
  vi.mocked(getTraceRun).mockResolvedValue({ run_id: 'x', spans: [] } as any)
})

describe('观测页 · 查 run 的空态', () => {
  it('⭐⭐ 查到一个没有 span 的 run → 必须给出说明, 不是空白代码框', async () => {
    render(<ObservabilityPage />)

    const input = await screen.findByTestId('trace-run-input')
    fireEvent.change(input, { target: { value: 'run_not_exist' } })
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 13 })

    await waitFor(() => {
      expect(
        screen.queryByTestId('trace-run-empty'),
        '查不到 run 却没有任何说明 —— 用户分不清"没有 span"与"run 不存在"',
      ).toBeTruthy()
    })

    const text = (screen.getByTestId('trace-run-empty').textContent || '').trim()
    expect(text.length, '说明是空的').toBeGreaterThan(0)
    // ⭐ 也不能再渲染那个空的代码框(那才是"静默空白")
    expect(document.querySelectorAll('.code-pane, .codepane').length).toBe(0)
  })
})
