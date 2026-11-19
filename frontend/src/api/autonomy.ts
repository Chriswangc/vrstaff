/**
 * api/autonomy.ts — 「自主运行」数据源（Super-agent 批次 6）
 *
 * 对应后端 backend/app/api/autonomy.py (GET /api/observability/autonomy)
 *          backend/app/api/settings.py (GET/PUT /api/settings)
 *
 * ⭐ 为什么单独一个 api 模块: 看门狗 / Trigger 漏斗 / 投机任务是"自主运行"
 *   机制自己的观测面, 与 trace(编排侧) 和 dashboard(业务侧) 的刷新节奏、
 *   语义都不同 —— 单独一个端点 + 单独一个 api 模块, 三块数据同源同时刻。
 *
 * ⭐ 降级契约 (spec §7): 本端点**恒 200**, 单源失败以 degraded=true 说真话
 *   (健康语义分界线: 部分失败的数据端点不用状态码)。前端对 degraded 的源
 *   必须显示「取不到」而不是把空数组/空对象渲染成"没有事件/漏斗全零"。
 */

import { request } from './client'

/** 看门狗事件（task_events 里 actor='watchdog' 的判罚行） */
export interface WatchdogEvent {
  task_id: string
  from_status: string
  to_status: string
  reason: string
  created_at: string
  title: string | null
  source: string | null
}

/** Trigger 过滤漏斗（口径由后端 trigger_inbox.funnel_counts 决定, 前端不许自己算） */
export interface TriggerFunnel {
  received: number
  prefilter_passed: number
  prefilter_rejected: number
  llm_accepted: number
  llm_pending: number
  llm_rejected: number
  task_created: number
  skipped: number
}

/** 投机任务列表的一行 */
export interface SpeculativeTask {
  task_id: string
  title: string
  status: string
  employee_id: string
  conversation_id: string | null
  created_at: string
  is_active: boolean
}

/**
 * ⭐⭐ 投机判据计数 (2026-11-19 批次 UX-v4 · PRD B-01 / AI 规约 §3.1)。
 *
 * ⚠️ `judge_hit_rate` 的 `null` 是后端给的「**判据一次都没被调用过**」
 *   ⇒ 语义是**未知**, 不是 0%。渲染成 0% 就是谎报。
 */
export interface SpeculativeCounters {
  /** 任务表里 source='speculative' 的总条数 (不受列表 20 条上限影响)。0 = 真的一条都没建出来 */
  created_total: number
  /** 判据命中次数 (记在建任务之前)。0 = 从没命中过 */
  judge_hit: number
  /** 判据未命中次数。0 = 从没未命中过 */
  judge_miss: number
  /** 命中率 0..1；`null` = 判据一次都没被调用过 ⇒ **未知, 不是 0%** */
  judge_hit_rate: number | null
}

/**
 * ⭐⭐ 投机结果的交付链状态 (当前恒未实现)。
 *
 * ⚠️ `referenced_count` 恒为 `null` ⇒ 语义是「**未知**」(交付链未实现),
 *   **不是 0 次**。面板显示 0 就是谎报 (AI 规约 §5.2)。
 */
export interface SpeculativeDelivery {
  /** false = 交付链未实现 */
  implemented: boolean
  /** `null` = **未知**(交付链未实现), 不是 0 */
  referenced_count: number | null
  /** 后端写死的说明文案 —— 直接展示, 前端不要另写 */
  note: string
}

/**
 * ⭐⭐ 巡检状态 —— 四个 super-agent 开关的**共同前置**。
 *
 * ⚠️ 降级口径: `degraded=true` 时上面的布尔字段一律是 `null`(未知),
 *   **不写 false** —— 否则面板会把「读不出来」显示成「巡检没在跑」。
 */
export interface PatrolStatus {
  /** 配置层: 该跑吗 (TASK_SCHEDULER_ENABLED)。`null` = 取不到 */
  scheduler_enabled: boolean | null
  /** 进程层: 本进程巡检协程活着吗。`null` = 取不到 */
  loop_alive: boolean | null
  /** 两者皆真才为 true。`null` = 取不到 */
  running: boolean | null
  /** 上次落过心跳的时刻 (ISO8601 UTC)；`null` = 从没落过心跳(开关全关期间不落盘) */
  last_patrol_at: string | null
  /** 上次巡检有没有产出；`null` = 从没落过心跳(未知)；`false` = 落过但空转 */
  last_patrol_produced: boolean | null
  /** 那一轮的计数明细 (空对象 = 没有心跳或心跳里没细节) */
  last_patrol_detail: Record<string, unknown>
  /** 当前开着的 super_agent.* 开关键名；`[]` = 四个全关 */
  switches_on: string[]
  /** 机制为什么不会生效 (空数组 = 前置满足) */
  blockers: string[]
  /** 该源读不出来 */
  degraded: boolean
}

export interface AutonomySnapshot {
  watchdog: { events: WatchdogEvent[]; degraded: boolean }
  trigger: { funnel: TriggerFunnel; degraded: boolean }
  speculative: {
    tasks: SpeculativeTask[]
    counters: SpeculativeCounters
    delivery: SpeculativeDelivery
    degraded: boolean
  }
  switches: { values?: Record<string, boolean>; degraded: boolean }
  patrol: PatrolStatus
}

export function getAutonomySnapshot(): Promise<AutonomySnapshot> {
  return request<AutonomySnapshot>('/observability/autonomy')
}

/** 运行时开关（管理页「自主运行开关」区数据源） */
export interface SwitchItem {
  key: string
  value: boolean
  description: string
}

export function getSettings(): Promise<{ switches: SwitchItem[]; cache_ttl_seconds: number }> {
  return request<{ switches: SwitchItem[]; cache_ttl_seconds: number }>('/settings')
}

export function putSetting(key: string, value: boolean): Promise<{ key: string; value: boolean }> {
  return request<{ key: string; value: boolean }>(`/settings/${key}`, {
    method: 'PUT',
    body: JSON.stringify({ value }),
  })
}
