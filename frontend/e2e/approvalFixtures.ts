/**
 * ============================================================
 * approvalFixtures.ts — 审批链路的**夹具**与**真相源**
 * ============================================================
 *
 * ⭐⭐ 这里同时提供两类东西, 别混:
 *   ① 夹具: 造出一条**真的**停在风险闸上的待审批动作
 *   ② 真相源: 从**独立于界面**的地方读回事实, 供断言交叉核对
 *
 * ── ① 夹具为什么要"跑真任务"而不是"插一行数据库" ────────────────
 *   审批单**没有**造它的 API —— `repo.create_approval` 只被动作总线
 *   (app/actions/bus.py::_record) 调用, 所以审批单是"动作真的停在风险闸上"
 *   的**副产品**。想造夹具就只能真的跑一次任务。
 *   ⭐ 好消息: 跑任务走的是**真实链路**(真图 → 真员工 → 真 MCP server →
 *   真动作总线), 于是夹具天然是最真的那个。
 *
 * ── ⭐⭐ 发起人必须是**另一个角色**, 否则夹具永远批不掉 ──────────
 *   审批单的 requested_by = **任务发起人**(app/tasks/runner.py:235
 *   `user_id = task.get("created_by")`), 而自审批会被拦
 *   (app/tasks/approval.py::self_approval_denied —— 批准与拒绝**都**拦)。
 *   ⇒ 用 admin 建的任务, admin 自己永远批不掉它 ⇒ 那条待办会**永远挂着**,
 *     把后面"审批中心为空"的用例全部污染。
 *   ⇒ 所以夹具一律由 **editor** 发起, **admin** 审批 —— 这也正是
 *     "执行与审批分离"在夹具层面的体现。
 *
 * ── ② 真相源: 三个**互相独立**的来源 ──────────────────────────────
 *   · 业务系统自己: backend/mcp_servers/state/finance.json
 *     ⭐ 这是**效果层**的证据: 报销单有没有真的进到财务系统。
 *     账本说 "EXECUTED" 只是账本**声称**执行过; 财务系统里那张单子
 *     才是"真的执行了"。
 *   · 后端 API: /api/tasks/{id}/actions (动作账本)
 *   · 界面: 审批中心 / 任务台的动作账本
 */

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { APIRequestContext } from '@playwright/test'
import { apiGet, apiPostWithToken } from './api'

const __dirname = fileURLToPath(new URL('.', import.meta.url))

/**
 * 财务系统(MCP demo server)的状态文件。
 *
 * ⚠️ 它由 **MCP server 子进程**写(不是后端写的), 路径由
 *   app/mcp_servers/_common.py::STATE_DIR 从 `__file__` 推导
 *   ⇒ 就是仓库里的 backend/mcp_servers/state/finance.json。
 * ⚠️ E2E 没给 MCP_STATE_DIR 指临时目录 ⇒ 这个文件是**跨运行共享**的。
 *   ⇒ 断言必须用**增量**(条数/新增 id), 不能用"绝对值"——
 *   绝对值会被别的用例(比如 taskflow 批的那条)带偏。
 */
const FINANCE_STATE_PATH = resolve(__dirname, '..', '..', 'backend', 'mcp_servers', 'state', 'finance.json')

export interface ApprovalRow {
  id: number
  task_id: string
  action_id: number
  requested_by: string
  /**
   * ⭐ 发起人的可读名 (2026-10-30 批次 8-N)。
   * 后端按 user_id / username **两套口径**都解析 —— 库里的存量两种都落过。
   */
  requested_by_name?: string | null
  /** pending | approved | rejected | expired */
  status: string
  decided_by: string | null
  /** ⭐ 审批人的可读名 (2026-10-30 批次 8-N)。 */
  decided_by_name?: string | null
  decision_note: string | null
  decided_at: string | null
  expires_at: string | null
  created_at: string
  /**
   * ⭐ 任务标题 (2026-10-30 批次 8-N, 后端 JOIN tasks 补的)。
   * 为 null = 后端没 JOIN 到任务行(LEFT JOIN 的退化情形)。
   */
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

/** 财务系统里的一张报销单。 */
export interface Reimbursement {
  employee: string
  amount: number
  category: string
  status: string
}

/**
 * 读财务系统的报销单集合。文件不存在 = 还没有任何报销单 ⇒ 空集合。
 *
 * ⭐ 读**失败**必须抛, 不能回空集合: 文件读不出来(权限/编码)与
 * "真的没有单子"是两件完全不同的事, 混起来就是一次静默的假绿。
 */
export function readFinanceReimbursements(): Record<string, Reimbursement> {
  let raw: string
  try {
    raw = readFileSync(FINANCE_STATE_PATH, 'utf-8')
  } catch (e: any) {
    if (e?.code === 'ENOENT') return {}
    throw new Error(`读财务系统状态失败 (${FINANCE_STATE_PATH}): ${e?.message ?? e}`)
  }
  try {
    const parsed = JSON.parse(raw) as { reimbursements?: Record<string, Reimbursement> }
    return parsed.reimbursements ?? {}
  } catch (e: any) {
    throw new Error(`财务系统状态不是合法 JSON (${FINANCE_STATE_PATH}): ${e?.message ?? e}`)
  }
}

/** 动作账本。 */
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
 * @param token **发起人**的 token(必须是 editor 之类的非审批角色 ——
 *   理由见文件头)。
 *
 * 流程: 建任务 → 跑它 → 等审批单出现。
 * ⚠️ 跑任务要真的进图, 本机降级档几十秒 ⇒ 超时给到 5 分钟。
 */
export async function createPendingApproval(
  request: APIRequestContext,
  opts: { token: string; title: string },
): Promise<PendingApproval> {
  const task = await apiPostWithToken<{ task_id: string }>(
    request,
    '/api/tasks',
    opts.token,
    {
      title: opts.title,
      // ⭐ 目标必须明确要求"实际提交" —— 停在只读查询上就不会产生审批单。
      goal:
        '请为市场部张三提交一笔报销: 金额 899 元, 类别 餐饮费。' +
        '要求实际提交进财务系统, 不要只查询政策。',
      acceptance_criteria: '财务系统里真的出现这笔报销',
      employee_id: 'finance',
    },
  )
  const taskId = task.task_id

  await apiPostWithToken(request, `/api/tasks/${taskId}/run`, opts.token, undefined, {
    timeout: 300_000,
  })

  const body = await apiGet<{ approvals: ApprovalRow[]; total: number }>(
    request,
    '/api/approvals?status_filter=pending',
  )
  const rows = body.approvals
  const hit = rows.find((r) => r.task_id === taskId)
  if (!hit) {
    throw new Error(
      `任务 ${taskId} 跑完却没有待审批单 —— EXTERNAL 动作没有卡在风险闸上。` +
        `当前待批: ${rows.map((r) => `${r.id}@${r.task_id}`).join(', ') || '(空)'}`,
    )
  }
  return {
    taskId,
    approvalId: hit.id,
    actionId: hit.action_id,
    title: opts.title,
    requestedBy: hit.requested_by,
  }
}
