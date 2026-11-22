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
  /**
   * ⭐⭐ 降级标志 (2026-10-31 批次 8-T)。
   *
   * 后端聚合 trace 账本失败时会返回**全 0** —— 而「0 次运行 / 0 次 LLM 调用」
   * 与「账本读不出来」在数据上完全一样 ⇒ 配了单价还会显示「¥0.00」。
   * ⇒ 一次 SQLite 故障被读成「我们没花钱」—— 而这个面板的**全部用途**就是控成本。
   * ⇒ true = 这批数字**算不出来**, 界面必须显示「取不到」。
   */
  degraded?: boolean
  runs: number
  /**
   * ⭐ 实际覆盖的窗口天数 (2026-10-30 批次 8-L)。
   *
   * ⭐ 为什么必须有: trace 保留期默认 7 天, 而请求的是"近 30 天" ——
   *   30 天窗口里后 23 天**恒为空**。界面写「近 30 天」是不实的。
   *   ⇒ 后端按保留期收敛窗口并把这个值下发, 界面据此渲染,
   *     **不许写死"7 天"或"30 天"** —— 那都是第二份真相源。
   */
  window_days: number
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
  /**
   * ⭐ 引用合规率 (2026-10-22, B-5): 指向**真实证据**的引用占比。
   * ⚠️ null = **没有数据** (近 30 天没有任何引用被记录), 与 0 是两回事:
   *   0 是在断言"一条引用都没有", null 是"还没测过"。
   *   前端必须显示成 "—", 显示 0% 是在替后端编一个结论。
   */
  citation_compliance_rate: number | null
  /**
   * ⭐ 幻觉引用率 (2026-10-22, B-5): 指向**不存在**的证据的引用占比。
   * ⚠️ 同样 null = 没数据, 不能当 0 显示 (那是在说"没有幻觉")。
   */
  hallucination_citation_rate: number | null
  /** 分项计数 (合规引用 / 幻觉引用 / 引用总数) */
  citation_cited: number
  citation_unknown: number
  citation_total: number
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
  /**
   * ⭐⭐ 降级标志 (2026-10-31 批次 8-T): 账本读不出来时 rows/totals 全是 0,
   *   而「0 次调用」与「读不出来」同形 ⇒ 界面必须显示「取不到」。
   */
  degraded?: boolean
  /**
   * ⭐ 实际覆盖的窗口天数 (2026-10-30 批次 8-L)。
   *
   * 同 TracesSummary.window_days: 按 trace 保留期收敛, 不许写死。
   */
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

/**
 * 单条 span (后端 agent_traces 的一行)
 *
 * ⭐ meta 里带 citation_cited / citation_unknown (B-5): 那是 safety 节点
 *   做引用校验时产出的计数 —— 没有它, "引用合规率"就只是一个没有出处的数字。
 */
export interface TraceSpan {
  kind: 'node' | 'llm' | 'tool' | string
  name: string
  duration_ms: number
  status: string
  tokens_in: number | null
  tokens_out: number | null
  meta: Record<string, any>
  created_at: string
}

/** 单次运行的 span 明细 */
export interface TraceRunDetail {
  run_id: string
  spans: TraceSpan[]
}

/**
 * 拉取单次运行的 span 明细 (2026-10-22, B-6)
 *
 * ⭐ 这是「查看本次 trace」入口的数据源: 后端 done 事件下发 run_id,
 *   前端拿它换这一轮的节点/LLM/工具逐条耗时。
 * ⚠️ 路由顺序: 后端把 /cost 与 /summary 注册在 /{run_id} **之前** ——
 *   FastAPI 按注册顺序匹配路径参数, 否则字面量端点会被 run_id 吃掉。
 */
export async function getTraceRun(runId: string): Promise<TraceRunDetail> {
  return request<TraceRunDetail>(`/traces/${encodeURIComponent(runId)}`)
}

/**
 * ============================================================
 * 「最近运行」列表 (设计 P2-5 · 后端批次 B2 已落地)
 * ============================================================
 *
 * ⭐ 端点: `GET /api/traces/recent?limit=N` (backend/app/api/traces.py::recent_traces)
 *   —— 2026-11-19 批次 B2 就有了, 本批是**前端零消费者**的补齐 (契约零改动)。
 *
 * ⚠️ 字段口径**照抄后端**, 前端不许自己解释:
 *   · `started_at`  —— 本次运行的**第一条** span 的时间 (开始时间)。
 *     ⚠️ 不是 `created_at` —— 那是 MAX(**最后**一条), 拿来当开始时间是**反的**。
 *   · `duration_ms` —— 本次运行的**墙钟耗时** (last − first, 秒级粒度)。
 *     与 node_ms/tool_ms/llm_ms 的区别: 那三个是**各段耗时之和**(可含嵌套),
 *     这一项是这次运行**跨了多久**。
 *   · `status`      —— `error` / `ok` (任一 span 报错即 error)。
 *   · `errors`      —— 报错 span 的条数。
 */

/** 本次运行的状态: 后端只发 `error` / `ok` (任一 span 报错即 error)。 */
export type RecentTraceStatus = 'error' | 'ok' | (string & {})

/** 最近运行的一行 (后端 /api/traces/recent 的元素) */
export interface RecentTraceRow {
  run_id: string
  /** 所属会话 (后端可能不下发 ⇒ null) */
  thread_id: string | null
  /**
   * ⭐ 本次运行的**开始**时间 (第一条 span 的时间)。
   * ⚠️ 别拿 `created_at` 当开始时间 —— 它是 MAX(最后一条)。
   */
  started_at: string
  /** 最后一条 span 的时间 (后端 MAX(created_at)) */
  created_at: string
  /** 本次运行的 span 条数 */
  span_count: number
  node_ms: number
  tool_ms: number
  llm_ms: number
  /** 报错 span 的条数 */
  errors: number
  tokens_in: number
  tokens_out: number
  llm_calls_exact: number
  llm_calls_estimated: number
  /** 本次运行的墙钟耗时 (秒级粒度 ⇒ 亚秒的运行会显示 0) */
  duration_ms: number
  /** `error` / `ok` */
  status: RecentTraceStatus
}

/**
 * `/api/traces/recent` 的响应。
 *
 * ⭐⭐ `degraded` **必填**, 不许 optional:
 *   后端读不出来时返回 `{traces: [], degraded: true}` ——
 *   而「一次都没跑过」也是 `traces: []` ⇒ 两个状态在数据上**完全一样**。
 *   ⇒ 这个标志一旦 optional, 消费点就会漏判 ⇒ 一次 SQLite 故障被显示成
 *     「这段时间一次都没跑过」(这正是本项目反复禁止的那一类撒谎)。
 */
export interface RecentTracesSnapshot {
  /** 运行摘要行 (按最后一条 span 的时间倒序) */
  traces: RecentTraceRow[]
  /** 账本读不出来时为 true, 且 traces 为空 —— 界面必须显示「取不到」 */
  degraded: boolean
}

/** 「最近运行」默认拉多少条 (与后端端点默认值一致) */
export const RECENT_TRACES_DEFAULT_LIMIT = 20
/** 后端把 limit 夹在 1..100 —— 前端同口径, 不许传 0 / 负数 */
export const RECENT_TRACES_MIN_LIMIT = 1
export const RECENT_TRACES_MAX_LIMIT = 100

/**
 * 拉取最近 N 次运行的摘要 (观测页「最近运行」列表的数据源)。
 *
 * ⭐⭐ 为什么 limit 必须在**前端**也夹一道:
 *   SQLite 里 `LIMIT -1` 是**不限制** ⇒ 传 0/负数会一次把整张 trace 表拉出来
 *   (后端已经夹在 1..100, 但前端不该把"后端会救我"当成契约 ——
 *   后端一改, 前端这边就成了全表扫描)。
 *
 * @param limit 行数; 非法值(NaN / 0 / 负数 / 超范围)一律夹到 1..100
 */
export async function getRecentTraces(
  limit: number = RECENT_TRACES_DEFAULT_LIMIT,
): Promise<RecentTracesSnapshot> {
  const raw = Number.isFinite(limit) ? Math.trunc(limit) : RECENT_TRACES_DEFAULT_LIMIT
  const safe = Math.max(RECENT_TRACES_MIN_LIMIT, Math.min(raw, RECENT_TRACES_MAX_LIMIT))
  return request<RecentTracesSnapshot>(`/traces/recent?limit=${safe}`)
}
