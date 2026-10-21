/**
 * api/traces.ts — Agent 运行 trace / LLM 成本账目 API
 *
 * ⭐ 为什么成本面板要**单独**一个 api 模块, 而不是塞进 dashboard.ts:
 *   dashboard 守的是"知识资产与提问热度"(业务侧), traces 守的是
 *   "编排侧花了多少钱"(工程侧)。两者的刷新节奏与权限诉求都不同 ——
 *   成本数据在每次对话后都会变, 资产数据是导入时才变。
 *
 * ⚠️ 成本字段的口径由后端决定 (priced / estimated_total), 前端**不许自己算**:
 *   单价是产品策略 (config.LLM_*_PRICE_PER_MILLION), 写死在前端就变成
 *   两份真相源 —— 改了后端单价, 大盘还显示旧价, 而且没有任何报错。
 */

import { request } from './client'

/** 近 30 天聚合 + 成本估算 */
export interface TracesSummary {
  runs: number
  avg_node_ms: number
  avg_llm_ms: number
  tokens_in: number
  tokens_out: number
  errors: number
  llm_calls: number
  /** token 用量来自模型 usage 的调用数 (精确) */
  llm_calls_exact: number
  /** token 用量是本地估算的调用数 (估算) */
  llm_calls_estimated: number
  cost: LlmCostSummary
}

/** 成本估算块 */
export interface LlmCostSummary {
  currency: string
  /**
   * ⭐ 是否已配置单价。false = **不能**显示 ¥0.00 ——
   * "没配价"与"真没花钱"在数据上完全一样, 显示 ¥0 是在撒谎。
   */
  priced: boolean
  input_price_per_million: number
  output_price_per_million: number
  estimated_total: number
}

/** 按节点聚合的 LLM 账目一行 */
export interface LlmCostRow {
  /** 图节点名 (如 knowledge_agent / supervisor) */
  name: string
  calls: number
  calls_exact: number
  calls_estimated: number
  tokens_in: number
  tokens_out: number
  duration_ms: number
  estimated_cost: number
}

export interface LlmCostBreakdown {
  days: number
  rows: LlmCostRow[]
  totals: {
    calls: number
    tokens_in: number
    tokens_out: number
    duration_ms: number
    estimated_cost: number
  }
}

/** 拉取近 N 天聚合 + 成本估算 */
export async function getTracesSummary(): Promise<TracesSummary> {
  return request<TracesSummary>('/traces/summary')
}

/** 拉取按节点聚合的 LLM 成本账目 (谁在烧钱) */
export async function getLlmCostBreakdown(days = 30): Promise<LlmCostBreakdown> {
  return request<LlmCostBreakdown>(`/traces/cost?days=${days}`)
}
