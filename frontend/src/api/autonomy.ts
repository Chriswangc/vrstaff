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

export interface AutonomySnapshot {
  watchdog: { events: WatchdogEvent[]; degraded: boolean }
  trigger: { funnel: TriggerFunnel; degraded: boolean }
  speculative: { tasks: SpeculativeTask[]; degraded: boolean }
  switches: { values?: Record<string, boolean>; degraded: boolean }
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
