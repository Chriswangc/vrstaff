/**
 * ============================================================
 * LLM 成本面板 (LlmCostPanel) — 口径不许撒谎
 * ============================================================
 *
 * 不变量:
 *   1. ⭐ 没配单价 → 显示"未配置单价", **绝不显示 ¥0.00**
 *      "没配价"与"真没花钱"在数据上完全一样; 显示 ¥0 会让读的人以为
 *      "不花钱", 于是永远不会去配价 —— 一个会自己藏起来的洞。
 *   2. token 用量含估算 → 必须挂"估算"角标
 *      (把估算当精确展示, 比不展示更糟)
 *   3. 成本面板挂掉不许把整个大盘带崩 (附加信息, 不是主链路)
 *   4. 金额/次数/耗时的格式化口径固定, 避免各处自己拼字符串
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import LlmCostPanel, {
  formatCost,
  formatDuration,
  formatTokens,
} from '../src/components/LlmCostPanel'

const getTracesSummary = vi.fn()
const getLlmCostBreakdown = vi.fn()

vi.mock('../src/api/traces', () => ({
  getTracesSummary: (...args: unknown[]) => getTracesSummary(...args),
  getLlmCostBreakdown: (...args: unknown[]) => getLlmCostBreakdown(...args),
}))

function summary(overrides: Record<string, unknown> = {}) {
  return {
    runs: 12,
    avg_node_ms: 800,
    avg_llm_ms: 1500,
    tokens_in: 4000,
    tokens_out: 2000,
    errors: 0,
    llm_calls: 30,
    llm_calls_exact: 25,
    llm_calls_estimated: 5,
    cost: {
      currency: 'CNY',
      priced: true,
      input_price_per_million: 1,
      output_price_per_million: 2,
      estimated_total: 0.0123,
    },
    ...overrides,
  }
}

function breakdown(rows?: unknown[]) {
  return {
    days: 30,
    rows: rows ?? [
      {
        name: 'knowledge_agent',
        calls: 12,
        calls_exact: 12,
        calls_estimated: 0,
        tokens_in: 3000,
        tokens_out: 1500,
        duration_ms: 9000,
        estimated_cost: 0.006,
      },
      {
        name: 'supervisor',
        calls: 18,
        calls_exact: 13,
        calls_estimated: 5,
        tokens_in: 1000,
        tokens_out: 500,
        duration_ms: 12000,
        estimated_cost: 0.0063,
      },
    ],
    totals: {
      calls: 30,
      tokens_in: 4000,
      tokens_out: 2000,
      duration_ms: 21000,
      estimated_cost: 0.0123,
    },
  }
}

describe('成本格式化口径', () => {
  it('⭐ 没配单价时显示"未配置单价", 而不是 ¥0.00', () => {
    expect(formatCost(0, 'CNY', false)).toBe('未配置单价')
    expect(formatCost(12.5, 'CNY', false)).toBe('未配置单价')
    // ⚠️ 绝不能出现金额形态 —— 那等于宣称"这次没花钱"
    expect(formatCost(0, 'CNY', false)).not.toMatch(/[¥$]/)
  })

  it('已配单价时正常显示金额', () => {
    expect(formatCost(0, 'CNY', true)).toBe('¥0.00')
    expect(formatCost(0.0123, 'CNY', true)).toBe('¥0.0123')
    expect(formatCost(12.5, 'CNY', true)).toBe('¥12.50')
    expect(formatCost(3.2, 'USD', true)).toBe('$3.20')
  })

  it('token 数按量级缩写', () => {
    expect(formatTokens(0)).toBe('0')
    expect(formatTokens(999)).toBe('999')
    expect(formatTokens(1234)).toBe('1.2k')
    expect(formatTokens(2_500_000)).toBe('2.5M')
  })

  it('耗时按量级切换 ms / s', () => {
    expect(formatDuration(350)).toBe('350ms')
    expect(formatDuration(1500)).toBe('1.5s')
  })
})

describe('LlmCostPanel 渲染', () => {
  beforeEach(() => {
    getTracesSummary.mockReset()
    getLlmCostBreakdown.mockReset()
  })

  it('渲染各节点账目并标出估算部分', async () => {
    getTracesSummary.mockResolvedValue(summary())
    getLlmCostBreakdown.mockResolvedValue(breakdown())
    render(<LlmCostPanel />)

    await waitFor(() => {
      expect(screen.getByText('knowledge_agent')).toBeTruthy()
    })
    expect(screen.getByText('supervisor')).toBeTruthy()
    // 含估算 → 必须有"估算"角标
    expect(screen.getAllByText(/估算/).length).toBeGreaterThan(0)
  })

  it('⭐ 全部精确时**不**显示估算角标', async () => {
    getTracesSummary.mockResolvedValue(
      summary({ llm_calls_estimated: 0, llm_calls_exact: 30 }),
    )
    getLlmCostBreakdown.mockResolvedValue(
      breakdown([
        {
          name: 'knowledge_agent',
          calls: 30,
          calls_exact: 30,
          calls_estimated: 0,
          tokens_in: 4000,
          tokens_out: 2000,
          duration_ms: 21000,
          estimated_cost: 0.0123,
        },
      ]),
    )
    render(<LlmCostPanel />)

    await waitFor(() => {
      expect(screen.getByText('knowledge_agent')).toBeTruthy()
    })
    expect(screen.queryByText(/含估算/)).toBeFalsy()
  })

  it('未配单价时显示提示且不出现金额', async () => {
    getTracesSummary.mockResolvedValue(
      summary({
        cost: {
          currency: 'CNY',
          priced: false,
          input_price_per_million: 0,
          output_price_per_million: 0,
          estimated_total: 0,
        },
      }),
    )
    getLlmCostBreakdown.mockResolvedValue(breakdown())
    render(<LlmCostPanel />)

    await waitFor(() => {
      expect(screen.getAllByText('未配置单价').length).toBeGreaterThan(0)
    })
    expect(screen.getByText(/未配置模型单价/)).toBeTruthy()
    expect(screen.queryByText(/¥0\.00/)).toBeFalsy()
  })

  it('接口失败时显示"不可用"而不是崩溃', async () => {
    getTracesSummary.mockRejectedValue(new Error('boom'))
    getLlmCostBreakdown.mockRejectedValue(new Error('boom'))
    render(<LlmCostPanel />)

    await waitFor(() => {
      expect(screen.getByText(/成本数据不可用/)).toBeTruthy()
    })
  })

  it('无任何 LLM 调用记录时显示空态', async () => {
    getTracesSummary.mockResolvedValue(summary({ llm_calls: 0, llm_calls_estimated: 0 }))
    getLlmCostBreakdown.mockResolvedValue(breakdown([]))
    render(<LlmCostPanel />)

    await waitFor(() => {
      expect(screen.getByText(/暂无 LLM 调用记录/)).toBeTruthy()
    })
    // ⭐⭐⭐ 必须断言空态是 **Empty 组件**渲染的, 不是表格的占位行 ——
    //   8-T 给这张表补了 `locale={{ emptyText: '暂无 LLM 调用记录' }}` 兜底,
    //   于是"空态文案"在**两个分支**里都会出现 ⇒ 只断言文案的话,
    //   "空态分支被换掉"这个变异会**假绿**(实测: 变异注册表里那条
    //   「空态判据引入了第二个真相源」就是这么被 8-T 的改动变成假绿的)。
    expect(
      document.querySelector('.ant-empty'),
      '空态不是 Empty 组件渲染的 ⇒ 表格占位行冒充了空态(判据要盯**形态**, 不只盯文案)',
    ).toBeTruthy()
    expect(
      document.querySelector('.ui-table'),
      '没有调用记录时仍渲染 DataTable ⇒ 面板把空态交给了表格兜底, 而不是自己接管',
    ).toBeNull()
  })
})
