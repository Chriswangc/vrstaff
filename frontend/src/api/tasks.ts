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

/**
 * POST /tasks/{id}/run 的返回体。
 *
 * skipped 有值 = 本次**没有推进**(已是终态 / 状态不在可执行集 / 状态被并发推进)。
 * waiting_approval = 动作停在风险闸上等审批(任务 WAITING_APPROVAL)。
 */
export interface RunTaskResult {
  task_id: string
  status: string
  skipped?: string
  waiting_approval?: boolean
  verdict?: string
  error?: string
}

/**
 * 员工挂载的外部能力 (MCP server)。
 *
 * ⚠️ 风险档是 **server 级**的, 不是工具级 —— 后端 extensions.config.risk
 *    就只到 server 这层。要按工具分档得在 server 侧拆开, 前端不要臆造。
 */
export interface EmployeeCapability {
  server_id: string
  name: string
  risk: string
}

/** 每员工的轻量任务统计。active = 非终态任务数 (与 status 同源) */
export interface EmployeeStats {
  active: number
  done_7d: number
  failed_7d: number
}

export interface EmployeeItem {
  employee_id: string
  display_name: string
  title: string
  node: string
  handoff_targets: string[]
  /** 一句话职责。空串表示后端未声明, UI 须有兜底文案而非留白 */
  description: string
  /** 头像键 (= employee_id); 认不出时前端走 identicon 兜底 */
  avatar: string
  /** 推导式在线态: busy = 存在非终态任务。不是存储字段。
   *  后端还没补这个字段时为 undefined —— UI 据此不显示状态灯, 不猜 */
  status?: 'busy' | 'idle'
  /** 外部能力 (server 名称 + 风险档), 从 extensions 派生而非 EmployeeSpec */
  capabilities?: EmployeeCapability[]
  /**
   * 岗位职责 —— 这位员工负责办什么(后端 EmployeeSpec.duties 的只读投影)。
   *
   * ⚠️ 与上面的 `capabilities` **不是一回事**: 那个是"绑了哪些业务系统"
   *   (从 extensions 派生, 会随拓展管理页的启停/改绑而变), 这个是
   *   "岗位能办什么事"(profile 声明的静态文案)。两个名字必须分开 ——
   *   混用就会出现"能力栏写着财务系统、欢迎语却推荐支付网关"这种
   *   自相矛盾。
   *
   * 用途: 员工工作台的空态欢迎语与推荐词。取不到时前端应回落到
   * DomainProfile 的领域文案, 而不是留白。
   */
  duties?: string[]
  stats?: EmployeeStats
  /**
   * ⚠️ 后端仍会下发这个**裸 id 列表**, 但前端没有任何消费方 ——
   *   它是 capabilities 的子集, 后端保留只为向后兼容。
   *   展示能力一律读 capabilities(含名称与风险档), 别用这个。
   *   一致性由后端 tests/test_employees_roster_fields.py::
   *   test_no_orphan_server_bindings 保证。
   */
  mcp_servers?: string[]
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

/**
 * 手动驱动任务执行。对应后端 POST /tasks/{task_id}/run。
 *
 * ⭐ 为什么必须有这个入口:
 *   人工建的任务 **due_at 为空** —— 巡检的 scan_due 只捞"到期"任务
 *   (tasks.py: `due_at IS NOT NULL AND due_at <= now`), 所以调度器永远
 *   不会捡起它。而"运行任务"这个动作此前**前端完全没有调用方**:
 *   任务台只能建任务, 建完就永远停在 PENDING, 后面的执行 → 动作总线 →
 *   审批 → 恢复 整条链在浏览器里根本走不到。
 *
 * ⚠️ 需要 action:execute 权限(admin + editor); viewer 调用会被 403。
 *   审批权仍然只在 admin 手上 —— 执行与审批分离是数字员工的核心安全属性,
 *   前端藏按钮不构成防线, 后端双闸才是(见 app/actions/risk.py)。
 */
export async function runTask(taskId: string) {
  return request<RunTaskResult>(`/tasks/${taskId}/run`, { method: 'POST' })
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
