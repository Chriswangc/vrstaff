/**
 * api/tasks.ts — 数字员工任务域 API
 * 对应后端 backend/app/api/tasks.py
 *
 * ⭐ 为什么名册(employee)走独立端点而不是从任务里聚合:
 *   名册是**静态注册表**(启动期从 profile 派生), 任务账本是**动态数据**。
 *   混在一个接口里, 前端就得先建个任务才能看到"有几个员工" —— 而
 *   审批中心的下拉框、名册页的列表都要求"还没建任务就能看到员工"。
 */

import { request } from './client'

/** 任务状态。与后端 app/tasks/state_machine.py 的 TaskStatus 逐字一致。 */
export type TaskStatus =
  | 'PENDING'
  | 'PLANNING'
  | 'PLANNED'
  | 'EXECUTING'
  | 'WAITING_APPROVAL'
  | 'VERIFYING'
  | 'DONE'
  | 'FAILED'
  | 'CANCELLED'

export interface TaskItem {
  task_id: string
  title: string
  goal: string
  acceptance_criteria: string
  employee_id: string
  source: string
  created_by: string
  parent_task_id: string | null
  status: TaskStatus
  plan_json: string
  result_json: string
  conversation_id: string | null
  created_at: string
  updated_at: string
  finished_at: string | null
}

export interface TaskActionItem {
  id: number
  task_id: string
  step_index: number
  server_id: string
  tool_name: string
  args_json: string
  /** READ | WRITE | EXTERNAL | DESTRUCTIVE */
  risk_level: string
  /** EXECUTED | FAILED | REJECTED | PENDING_APPROVAL | EXECUTING */
  status: string
  idempotency_key: string
  result_json: string
  error: string | null
  approved_by: string | null
  approved_at: string | null
  created_at: string
  executed_at: string | null
}

export interface TaskEventItem {
  id: number
  task_id: string
  from_status: string
  to_status: string
  actor: string
  reason: string
  created_at: string
}

export interface ApprovalItem {
  id: number
  task_id: string
  action_id: number
  requested_by: string
  /** pending | approved | rejected | expired */
  status: string
  decided_by: string | null
  decision_note: string | null
  decided_at: string | null
  expires_at: string | null
  created_at: string
}

export interface EmployeeItem {
  employee_id: string
  display_name: string
  title: string
  node: string
  handoff_targets: string[]
  mcp_servers: string[]
}

// ------------------------------------------------------------
// 任务
// ------------------------------------------------------------

export async function listTasks(params?: {
  status?: string
  employee_id?: string
  limit?: number
}) {
  const q = new URLSearchParams()
  if (params?.status) q.set('status_filter', params.status)
  if (params?.employee_id) q.set('employee_id', params.employee_id)
  if (params?.limit) q.set('limit', String(params.limit))
  const qs = q.toString()
  return request<TaskItem[]>(`/tasks${qs ? `?${qs}` : ''}`)
}

export async function getTask(taskId: string) {
  return request<TaskItem>(`/tasks/${taskId}`)
}

export async function createTask(data: {
  title: string
  goal?: string
  acceptance_criteria?: string
  employee_id: string
  source?: string
}) {
  return request<TaskItem>('/tasks', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

export async function getTaskActions(taskId: string) {
  return request<TaskActionItem[]>(`/tasks/${taskId}/actions`)
}

export async function getTaskEvents(taskId: string) {
  return request<TaskEventItem[]>(`/tasks/${taskId}/events`)
}

// ------------------------------------------------------------
// 审批
// ------------------------------------------------------------

export async function listApprovals(status = 'pending') {
  return request<ApprovalItem[]>(`/approvals?status_filter=${status}`)
}

export async function decideApproval(
  approvalId: number,
  data: { approve: boolean; note?: string },
) {
  return request<ApprovalItem>(`/approvals/${approvalId}`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

// ------------------------------------------------------------
// 员工名册
// ------------------------------------------------------------

export async function listEmployees() {
  return request<{ employees: EmployeeItem[] }>('/employees')
}
