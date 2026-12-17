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

/**
 * 工作态 (2026-12-16 S5: 虚拟办公室退役, 类型从 api/office.ts 内联到此处)。
 * 取值与后端一致: running / awaiting_approval / queued / idle / unknown。
 */
export type WorkState = 'running' | 'awaiting_approval' | 'queued' | 'idle' | 'unknown'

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
  /**
   * ⭐ 审批人的**可读名**(2026-10-30 批次 8-N)。
   *
   * ⚠ 为 null 表示"后端没解析出来" —— 那时界面**回落到原始 id**,
   *   不显示编出来的名字(原始 id 至少是真的)。
   * ⚠ 原始 approved_by 仍在响应里: 名字给人看, id 给审计/排障用。
   */
  approved_by_name?: string | null
  approved_at: string | null
  created_at: string
  executed_at: string | null
}

export interface TaskEventItem {
  id: number
  task_id: string
  from_status: string
  to_status: string
  /**
   * 原始操作者标识。形态有四种: `user:<id|username>` / `employee:<id>` /
   * `system` / `queue` —— 还有一个历史形态是裸 id。
   */
  actor: string
  /**
   * ⭐ 操作者的**可读名**(2026-10-30 批次 8-N): 用户名 / 员工显示名 /
   *   "系统" / "队列"。解析不出来时为 null(界面回落到原始值)。
   */
  actor_name?: string | null
  reason: string
  created_at: string
}

export interface ApprovalItem {
  id: number
  task_id: string
  action_id: number
  requested_by: string
  /**
   * ⭐⭐⭐ 8-X: 定案后**恢复执行**的结果 (后端 resume_after_decision 的摘要)。
   *
   * 为什么前端必须读它 (2026-11-01 批次 8-X):
   *   后端定案成功但**恢复执行失败**时, 不会回滚定案(定案是事实),
   *   而是把失败写进 `resume.error` 一并返回 (app/api/tasks.py)。
   *   ⇒ 前端以前只弹「已批准, 任务将自动继续执行」—— 那是**界面许诺做不到的事**:
   *     任务其实停在原地, 而界面上没有任何迹象。
   *   ⇒ 现在读它: 有 error ⇒ 如实说"批准了, 但没跑起来 + 原因"。
   */
  resume?: {
    resumed?: unknown[]
    settled?: unknown[]
    final?: unknown
    error?: string
  }
  /**
   * ⭐ 发起人的**可读名**(2026-10-30 批次 8-N)。
   *
   * ⚠ 库里 requested_by 存量有**两套口径**(username / user_id),
   *   后端两种都试(见 app/auth/user_repo.py::resolve_user_display_names),
   *   所以这里拿到的名字一定指向"真的那一个人"。
   */
  requested_by_name?: string | null
  /** pending | approved | rejected | expired */
  status: string
  decided_by: string | null
  /** ⭐ 审批人的可读名(同上)。 */
  decided_by_name?: string | null
  decision_note: string | null
  decided_at: string | null
  expires_at: string | null
  created_at: string
  /**
   * ⭐ 任务标题(2026-10-30 批次 8-N, 后端 JOIN tasks 补的)。
   *
   * ⚠ 为 null = 后端没 JOIN 到任务行(LEFT JOIN 的退化情形)。
   *   那时界面回落到 task_id, 而不是把空串当标题。
   */
  task_title?: string | null
}

/**
 * ⭐ 任务列表的响应体: **一页** + **总数** (2026-10-30 批次 8-L)。
 *
 * 为什么不是裸数组:
 *   列表接口有 limit(默认 50), 裸数组时前端只能拿 `.length` 当"任务总数" ——
 *   数据量超过 limit 时那个数**永久封顶**(探针实测: 真实 60 条 → 徽标写 50)。
 *   ⇒ 总数必须由**后端按同一过滤条件**算, 前端不许猜。
 *
 * ⚠️ `total` 与 `tasks` 是**同一个集合**的两个数字:
 *   total = 符合当前过滤条件的全部条数; tasks = 其中前 limit 条。
 */
export interface TaskListResponse {
  tasks: TaskItem[]
  total: number
  /**
   * ⭐ **非终态**任务条数 (2026-10-30 批次 8-L)。
   *
   * 员工工作台那句「共 N 个任务，其中 M 个进行中」把两个数并排 ——
   * N 与 M 必须**同源同条件**, 否则读者拿 N 和 M 互相验算时会对不上。
   */
  active_total: number
}

/**
 * ⭐ 审批列表的响应体: 同上 (2026-10-30 批次 8-L)。
 *
 * ⚠️ total 按**与列表相同的 status 过滤**算 —— 审批中心徽标要的是
 *   "待我批的**全部**有多少", 不是"这一页有多少"。
 */
export interface ApprovalListResponse {
  approvals: ApprovalItem[]
  total: number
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
  /**
   * ⭐ 统计的**窗口天数** (2026-10-30 批次 8-P)。
   *
   * ⭐⭐ 此前界面自己写死「7 日完成」⇒ 第二份真相源: 改后端窗口只改得到一半,
   *   界面上会继续写着 7 日、而那个数其实是另一个窗口的。
   *   ⇒ 窗口由后端随统计**一起**下发。
   * ⚠️ 拿不到(旧后端 / 降级)时界面**不显示**这一项 —— 窗口未知就报未知,
   *   不许回落成写死的 7(与「unknown 必须存在」同一族)。
   */
  window_days?: number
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
  /**
   * ⭐⭐ **精确工作态**(2026-10-31 批次 8-U)。
   *
   * ⚠️ `status` 只有 busy/idle, 而 busy = "有**非终态**任务" ⇒
   *   WAITING_APPROVAL 也算 busy ⇒ 「N 名员工正在执行任务」把
   *   **等审批的人**算成"在执行" —— 而办公室页明明写着「等审批」(不是"在忙")。
   *   ⇒ 同一个人的两处口径分裂 ⇒ 两处都在说谎。
   *
   * ⇒ `work_state` 是后端与办公室**同一个**判据算出来的五态
   *   (running / awaiting_approval / queued / idle / unknown),
   *   凡是宣称"**正在执行/正在推进**"的地方都必须读它。
   *
   * ⚠️ `unknown` = 判据不可信(上游查询失败) ⇒ **不等于** idle。
   */
  work_state?: WorkState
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
  return request<TaskListResponse>(`/tasks${qs ? `?${qs}` : ''}`)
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
  return request<ApprovalListResponse>(`/approvals?status_filter=${status}`)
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
// 智能体名册（对外仍以 EmployeeItem 形状承载: 任务台/审批中心的
// 「派给哪个员工」下拉读 employee_id / display_name / title）
// ------------------------------------------------------------

/**
 * 后端名册端点是 `GET /api/agents`（由领域包 `agents:` 派生）。
 * 这里把 agent 字段映射成既有 EmployeeItem 形状, 避免把整棵任务台
 * 组件树改一遍字段名。
 */
export async function listEmployees(): Promise<{ employees: EmployeeItem[] }> {
  const res = await request<{
    agents?: Array<{
      agent_id: string
      id?: string
      name?: string
      title?: string
      description?: string
      duties?: string[]
      status?: 'busy' | 'idle'
      capabilities?: EmployeeCapability[]
      mcp_servers?: string[]
      stats?: EmployeeStats
    }>
    supervisor?: string
  }>('/agents')
  const agents = res.agents ?? []
  return {
    employees: agents.map((a): EmployeeItem => ({
      employee_id: a.agent_id,
      display_name: a.name || a.agent_id,
      title: a.title || '',
      node: a.agent_id,
      handoff_targets: [] as string[],
      description: a.description || '',
      avatar: a.agent_id,
      status: a.status,
      capabilities: a.capabilities,
      duties: a.duties,
      stats: a.stats,
      mcp_servers: a.mcp_servers,
    })),
  }
}
