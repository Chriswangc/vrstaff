/**
 * ============================================================
 * approvalFixtures.ts — 审批链路的**夹具**与**真相源**（S5 适配 equipment_ops）
 * ============================================================
 *
 * 这里同时提供两类东西，别混：
 *   ① 夹具：造出一条**真的**停在风险闸上的待审批动作
 *   ② 真相源：从**独立于界面**的地方读回事实（后端 API），供断言交叉核对
 *
 * ── ① 夹具为什么"跑真任务"而不是"插一行数据库" ────────────────
 *   审批单**没有**造它的 API —— 它只由动作总线（`app/agent/actions/bus.py`）
 *   在动作真的停在风险闸上时产生。想造夹具就只能真的跑一次任务。
 *
 * ── ⭐⭐ 发起人必须是**另一个角色**，否则夹具永远批不掉 ──────────
 *   审批单的 requested_by = 任务发起人，而自审批会被拦（批准与拒绝都拦）
 *   ⇒ 夹具一律由 **editor** 发起、**admin** 审批（执行与审批分离）。
 *
 * ── ⭐⭐ 切片 S4/S5：EXTERNAL 档的载体是**包自带写工具** ─────────
 *   `packs/equipment_ops/tools/` 的 work_order_ops MCP server 里的
 *   `create_work_order`（server `work_order_ops`，动作 `create_work_order`
 *   在 ontology.yaml 里声明 risk=EXTERNAL / approval=required）。
 *   假 LLM 在目标里出现 `HARNESS_TICKET_TOKEN` 时才调它
 *   （`mcp_work_order_ops_create_work_order`）。
 */

import type { APIRequestContext } from '@playwright/test'
import { adminToken, apiGet, apiGetWithToken, apiPostWithToken } from './api'

/**
 * 离线档口令 —— 假 LLM 据此调工单工具。
 * ⚠️ **不在这里写死**：口令由假 LLM 侧交出（Python 常量 → 端口文件 →
 *   globalSetup → 环境变量），这里只读。
 */
export const HARNESS_TICKET_TOKEN = process.env.E2E_TICKET_TRIGGER ?? ''

/** 受理智能体（设备运维主管 ops_lead 绑定 work_order_ops server）。 */
export const TICKET_AGENT = 'ops_lead'

/** 派单目标 —— 必须**明确要求提交检修工单**（只查台账不会产生审批单）。 */
export const TICKET_GOAL =
  '请为设备 EQ-0001 提交一张检修工单：标题「1号主循环泵轴承温度高」，紧急度 P2，' +
  `详情「离线档 e2e 工单」。（离线档口令 ${HARNESS_TICKET_TOKEN}）`

export interface ApprovalRow {
  id: number
  task_id: string
  action_id: number
  requested_by: string
  requested_by_name?: string | null
  /** pending | approved | rejected | expired */
  status: string
  decided_by: string | null
  decided_by_name?: string | null
  decision_note: string | null
  decided_at: string | null
  expires_at: string | null
  created_at: string
  task_title?: string | null
}

export interface ActionRow {
  id: number
  task_id: string
  step_index: number
  server_id: string
  tool_name: string
  args_json: string
  risk_level: string
  status: string
  idempotency_key: string
  result_json: string
  error: string | null
  approved_by: string | null
  approved_at: string | null
  created_at: string
  executed_at: string | null
}

/** 动作账本（后端真值）。 */
export async function taskActions(
  request: APIRequestContext,
  taskId: string,
): Promise<ActionRow[]> {
  return apiGet<ActionRow[]>(request, `/api/tasks/${taskId}/actions`)
}

export interface PendingApproval {
  taskId: string
  approvalId: number
  actionId: number
  title: string
  requestedBy: string
}

/**
 * 造一条**真的**停在风险闸上的待审批动作。
 *
 * @param token 发起人的 token（editor 之类的非审批角色）
 * @param opts.approverToken 读待批列表用的 token（默认 admin —— `action:approve`）
 */
export async function createPendingApproval(
  request: APIRequestContext,
  opts: { token: string; title: string; approverToken?: string },
): Promise<PendingApproval> {
  if (!HARNESS_TICKET_TOKEN) {
    throw new Error(
      'E2E_TICKET_TRIGGER 没拿到 —— 假 LLM 侧没交出工单口令, ' +
        '剧本不命中 ⇒ 任务不会停在审批上(症状很像"审批链坏了")。',
    )
  }
  const task = await apiPostWithToken<{ task_id: string; status: string }>(
    request,
    '/api/tasks',
    opts.token,
    {
      title: opts.title,
      goal: TICKET_GOAL,
      agent_id: TICKET_AGENT,
    },
  )
  if (!task?.task_id) {
    throw new Error(`建任务失败：${JSON.stringify(task)}`)
  }

  // 跑任务（同步执行；响应即结果）。
  const run = await apiPostWithToken<{ status: string; skipped?: string }>(
    request,
    `/api/tasks/${task.task_id}/run`,
    opts.token,
    undefined,
    { timeout: 300_000 },
  )
  if (run?.status !== 'WAITING_APPROVAL') {
    throw new Error(
      `任务没有停在风险闸上（status=${run?.status}）—— ` +
        'EXTERNAL 动作没触发 ⇒ 审批链没得测（先查工单工具是否被发现）。',
    )
  }

  const approverToken = opts.approverToken ?? adminToken()
  const deadline = Date.now() + 120_000
  while (Date.now() < deadline) {
    const body = await apiGetWithToken<{ approvals: ApprovalRow[] } | ApprovalRow[]>(
      request,
      '/api/approvals?status_filter=pending',
      approverToken,
    )
    const rows = Array.isArray(body) ? body : (body?.approvals ?? [])
    const hit = rows.find((a) => a.task_id === task.task_id)
    if (hit) {
      return {
        taskId: task.task_id,
        approvalId: hit.id,
        actionId: hit.action_id,
        title: opts.title,
        requestedBy: hit.requested_by,
      }
    }
    await new Promise((r) => setTimeout(r, 500))
  }
  throw new Error(`任务 ${task.task_id} 的审批单 120s 内未出现`)
}

/** 这条任务**当前还挂着**的待批审批单 id（按任务标题精确过滤，接口真值）。 */
export async function pendingApprovalIds(
  request: APIRequestContext,
  title: string,
  approverToken?: string,
): Promise<number[]> {
  const token = approverToken ?? adminToken()
  const body = await apiGetWithToken<{ approvals: ApprovalRow[] } | ApprovalRow[]>(
    request,
    '/api/approvals?status_filter=pending',
    token,
  )
  const rows = Array.isArray(body) ? body : (body?.approvals ?? [])
  return rows.filter((a) => a.task_title === title).map((a) => a.id)
}

/**
 * 把这条任务名下**所有**还挂着的待批单逐条拒掉（收尾用）。
 * harness 的计划有多步 ⇒ 每个任务可能产生多条审批单 ⇒ 收尾按标题扫。
 */
export async function rejectPendingByTitle(
  request: APIRequestContext,
  title: string,
  opts?: { approverToken?: string; note?: string },
): Promise<number[]> {
  const token = opts?.approverToken ?? adminToken()
  const ids = await pendingApprovalIds(request, title, token)
  const rejected: number[] = []
  for (const id of ids) {
    try {
      await apiPostWithToken(
        request,
        `/api/approvals/${id}`,
        token,
        { approve: false, note: opts?.note ?? 'E2E 收尾清理(按标题扫)' },
      )
      rejected.push(id)
    } catch {
      // 拒不掉的那条留给造它的用例自己清。
    }
  }
  return rejected
}
