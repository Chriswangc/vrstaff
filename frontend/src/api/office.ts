/**
 * ============================================================
 * api/office.ts — 虚拟办公室数据源
 * 对应后端 backend/app/api/tasks.py (GET /office, GET /office/{employee_id})
 * ============================================================
 *
 * ⭐ 为什么办公室**不**复用 api/tasks.ts 的 listEmployees:
 *   侧栏的 30s 名册轮询已经在拉 /api/employees 了。若办公室也拉它,
 *   同一个端点就会被两处轮询 —— 那是真正要避免的"两套真相源"。
 *   所以办公室只请求**自己那一个**端点, 一次拿全它需要的一切:
 *   姓名 / 头像 / 能力 / 转交 / 统计 / 当前任务 / 最近动作。
 *   两个端点各管各的资源, 互不重叠。
 *
 * ⚠️ 后端下发的是**状态值**(running / awaiting_approval / ...),
 *   中文名与颜色由前端映射(stores/workforce.ts::WORK_STATE_LABELS 与
 *   theme/semantic.ts::WORK_STATE_TONES) —— 与既有纪律一致:
 *   "状态机的取值是内核契约, 但'徽标长什么样'是展示层的事"。
 */

import { request } from './client'

/**
 * 工作态。
 * ⚠️ unknown 不是一个可选兜底 —— 它是"判据不可信"的显式读法。
 *   后端在统计查询失败时下发 unknown, 前端据此渲染"状态未知",
 *   **绝不能**落回"空闲"(那会把一次数据库故障显示成"全员没干活")。
 */
export type WorkState = 'running' | 'awaiting_approval' | 'queued' | 'idle' | 'unknown'

/** 办公室概览里的一行(一张工位卡) */
export interface OfficeEmployee {
  employee_id: string
  display_name: string
  title: string
  description: string
  avatar: string
  /** 执行中 / 等审批 / 排队待跑 / 空闲 / 状态未知 */
  work_state: WorkState
  /**
   * ⭐ 等审批任务数 —— **独立于** work_state 的计数。
   *   一个既在执行、又有任务卡着等人批的员工, 两件事都要看得见:
   *   活动条回答"在不在动", 这枚徽标回答"有没有卡住"。
   */
  waiting_approval_count: number
  active_task_count: number
  /**
   * 任务统计。**降级时为 null**(取不到), 而不是 {0,0,0} ——
   * 0 与"没数据"是两回事(见 EmployeesRoster 的降级纪律)。
   */
  stats: {
    active: number
    done_7d: number
    failed_7d: number
    /** ⭐ 统计窗口天数 (2026-10-30 批次 8-P): 界面按它渲染「N 日完成」。 */
    window_days?: number
  } | null
  /** 当前任务(最近更新的非终态任务); 没有则 null */
  current_task: OfficeTask | null
  /** 最近一次动作; 从未动过手则 null */
  last_action: OfficeAction | null
  capabilities: { server_id: string; name: string; risk: string }[]
  handoff_targets: string[]
}

/** 任务(办公室视角的精简形状) */
export interface OfficeTask {
  task_id: string
  title: string
  goal: string
  status: string
  source: string
  created_at: string
  updated_at: string
}

/** 动作(办公室视角的精简形状) */
export interface OfficeAction {
  id: number
  task_id: string
  step_index: number
  server_id: string
  tool_name: string
  risk_level: string
  status: string
  created_at: string
  executed_at: string
  /** 动作所属任务的标题 —— 没有它就不知道"是哪件事" */
  task_title: string
}

/** 抽屉用的单员工详情 */
export interface OfficeEmployeeDetail extends OfficeEmployee {
  duties: string[]
  active_tasks: OfficeTask[]
  recent_tasks: OfficeTask[]
  actions: OfficeAction[]
  degraded: boolean
  /**
   * ⭐⭐ 任务**总数**(2026-10-31 批次 8-U)。
   *
   * ⚠️ 为什么必须单独下发: `recent_tasks` 只有**最近 20 条**(后端 limit),
   *   而抽屉标题此前写「任务 (recent_tasks.length)」⇒ 这位员工有 137 条任务时,
   *   界面显示「任务 (20)」⇒ **一句关于现实的假话**。
   *   ⇒ 标题用这个**权威总数**, 并把"显示了几条"分开说。
   *
   * ⚠️ 取不到时为 0 且 `degraded=true` ⇒ 界面必须显示「—」而不是「共 0 条」。
   */
  task_total?: number
}

/** 概览响应 */
export interface OfficeOverview {
  employees: OfficeEmployee[]
  /** ⭐ 上游判据不可信(统计或非终态任务查询失败) → 全员 work_state="unknown" */
  degraded: boolean
  /** 最近动作是否可用(不可用时 last_action 一律 null) */
  last_action_available: boolean
  /** 后端认得的工作态取值(供前端做防御性映射) */
  work_states: string[]
}

/** 全员概览(办公室页的轮询对象 —— 一次请求拿全员) */
export async function listOffice() {
  return request<OfficeOverview>('/office')
}

/** 单员工详情(抽屉用 —— 点开时才拉, 不进概览轮询) */
export async function getOfficeEmployee(employeeId: string) {
  return request<OfficeEmployeeDetail>(`/office/${encodeURIComponent(employeeId)}`)
}
