/**
 * api/workflows.ts — 自定义工作流定义 API
 * 对应后端 backend/app/api/workflows.py
 *
 * ⭐ 为什么单独一个 api 文件（而不是塞进 tasks.ts）:
 *   工作流**定义**是一等资源（自己的生命周期 + 自己的权限码 workflow:manage），
 *   任务只是**引用**它 ⇒ 两条生命周期分开，权限也分开。
 *
 * ⭐ 步骤字段与后端 `app/tasks/workflow.py` 的 `WorkflowStep` 逐字一致:
 *   index / title / acceptance / instructions。
 *   `instructions`（执行说明）是**可选**的 —— 老数据没有它也读得动。
 */

import { request } from './client'

/** 工作流里的一步（线性步骤清单的一项）。 */
export interface WorkflowStep {
  index?: number
  /** 这一步做什么 */
  title: string
  /** 这一步怎样算做完（可判定）—— 必填 */
  acceptance: string
  /** 给人写的执行说明（可选）：这一步具体怎么做 */
  instructions?: string
}

/** 一条工作流定义。 */
export interface WorkflowItem {
  workflow_id: string
  name: string
  description: string
  steps: WorkflowStep[]
  /** 默认执行员工（建任务时预填，可覆盖） */
  default_employee_id: string
  /** 编辑一次 +1 —— 已建任务用的是**快照**，不受影响 */
  version: number
  /** 停用的工作流不能用于新建任务 */
  active: boolean
}

export interface WorkflowListResponse {
  workflows: WorkflowItem[]
  total: number
}

/** 写接口的请求体（建与改同形）。 */
export interface WorkflowInput {
  name: string
  description?: string
  default_employee_id?: string
  steps: WorkflowStep[]
}

/** 列工作流（读权限：task:read）。 */
export async function listWorkflows() {
  return request<WorkflowListResponse>('/workflows')
}

/** 建工作流（写权限：workflow:manage）。 */
export async function createWorkflow(data: WorkflowInput) {
  return request<WorkflowItem>('/workflows', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}

/** 改工作流（version +1；已建任务用快照，不受影响）。 */
export async function updateWorkflow(workflowId: string, data: WorkflowInput) {
  return request<WorkflowItem>(`/workflows/${workflowId}`, {
    method: 'PUT',
    body: JSON.stringify(data),
  })
}

/** 停用 / 启用。停用只影响「新建任务时能不能选」。 */
export async function setWorkflowActive(workflowId: string, active: boolean) {
  return request<WorkflowItem>(`/workflows/${workflowId}`, {
    method: 'PATCH',
    body: JSON.stringify({ active }),
  })
}

/**
 * 删工作流。
 *
 * ⚠️ 被任务引用过的**不许删**（后端 409）⇒ 只能停用。
 *   前端不预判 —— 后端才知道引用计数（前端猜就是两份真相源）。
 */
export async function deleteWorkflow(workflowId: string) {
  return request<void>(`/workflows/${workflowId}`, { method: 'DELETE' })
}
