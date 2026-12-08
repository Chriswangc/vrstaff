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
 *   ⭐ 好消息: 跑任务走的是**真实链路**(真 harness → 真领域工具 →
 *   真动作总线), 于是夹具天然是最真的那个。
 *
 * ── ⭐⭐ 发起人必须是**另一个角色**, 否则夹具永远批不掉 ──────────
 *   审批单的 requested_by = **任务发起人**, 而自审批会被拦
 *   (app/tasks/approval.py::self_approval_denied —— 批准与拒绝**都**拦)。
 *   ⇒ 用 admin 建的任务, admin 自己永远批不掉它 ⇒ 那条待办会**永远挂着**,
 *     把后面"审批中心为空"的用例全部污染。
 *   ⇒ 所以夹具一律由 **editor** 发起, **admin** 审批 —— 这也正是
 *     "执行与审批分离"在夹具层面的体现。
 *
 * ── ⭐⭐ 切片 3: EXTERNAL 档的载体换成了**包自带写工具** ──────────
 *   切片 2 · 2e 删掉四个演示 MCP server(hr/finance/sales/ops)之后,
 *   仓库里**再没有 EXTERNAL 档工具** ⇒ "动作停在风险闸上"没有对象
 *   ⇒ 这条夹具当时只能**抛错**。
 *   ⇒ 切片 3 给 IT 包加了**包自带**的写工具:
 *      `packs/it_support/tools/it_ticketing.py`(server `it_ticketing`,
 *      **EXTERNAL 档**, 绑给岗位 `it_support`)。
 *   ⇒ 夹具改成: 派一个 `it_support` 的任务, 目标里带**离线档口令**
 *     (假 LLM 据此调工单工具) ⇒ 动作真的停在风险闸上。
 *
 * ── ② 真相源: 三个**互相独立**的来源 ──────────────────────────────
 *   · 业务系统自己: **IT 工单状态文件**（包自带工具真的写出来的东西）
 *     ⇒ 「动作真的执行了」的**效果层**证据
 *     （动作账本只是账本的**声称** —— 它说执行了, 不等于业务系统里真有单子）。
 *   · 后端 API: /api/tasks/{id}/actions (动作账本) + /api/approvals
 *   · 界面: 审批中心 / 任务台的动作账本
 */

import { existsSync, readFileSync } from 'node:fs'
import type { APIRequestContext } from '@playwright/test'
import { adminToken, apiGet, apiGetWithToken, apiPostWithToken } from './api'

/**
 * ⭐ 离线档口令 —— 假 LLM 据此调工单工具。
 *
 * ⚠️ **不在这里写死**: 口令是假 LLM 条件剧本的匹配键, 两边各写一份就是
 *   第二真相源 ⇒ 改一边就静默失配(症状: 造不出待批单, 极像"审批链坏了")。
 *   ⇒ 由**假 LLM 侧**交出(Python 常量 → 端口文件 → globalSetup → 环境变量),
 *     这里只读。
 */
export const HARNESS_TICKET_TOKEN = process.env.E2E_TICKET_TRIGGER ?? ''

/** 受理岗位（IT 包里的 IT 服务台；它绑了 EXTERNAL 档的工单工具）。 */
export const TICKET_EMPLOYEE = 'it_support'

/** 派单目标 —— 必须**明确要求提交工单**（只查政策不会产生审批单）。 */
export const TICKET_GOAL =
  '请用 IT 工单工具提交一张工单：标题「支付网关 502」，紧急度 P1，' +
  `详情「下单页持续报错，影响下单」。（离线档口令 ${HARNESS_TICKET_TOKEN}）`

/** IT 工单系统里的一张工单。 */
export interface ItTicket {
  title: string
  urgency: string
  detail: string
  requester: string
  status: string
}

/**
 * ⭐⭐ 读**效果层证据源**：IT 工单状态文件（包里那个工具真的写出来的）。
 *
 * ⚠️ 为什么不能回空集合了事：
 *   回空集合 = 「业务系统里一张单子都没有」⇒ 断言会**假绿**
 *   （"批前没执行"与"证据源没了"看起来一模一样）⇒ 那正是最坏的失败方式。
 *   ⇒ 文件不存在 ⇒ 回 `{}`（**确实**一张都没有）；路径没注入 ⇒ **抛错**。
 */
export function readItTickets(): Record<string, ItTicket> {
  const path = process.env.E2E_TICKET_STATE_FILE
  if (!path) {
    throw new Error(
      '效果层证据源不存在：E2E_TICKET_STATE_FILE 没注入 ⇒ ' +
        '「批前没有工单 / 批后有工单」这条断言无法成立。',
    )
  }
  if (!existsSync(path)) return {}
  const raw = JSON.parse(readFileSync(path, 'utf-8')) as {
    tickets?: Record<string, ItTicket>
  }
  return raw?.tickets ?? {}
}

export interface ApprovalRow {
  id: number
  task_id: string
  action_id: number
  requested_by: string
  /**
   * 发起人的可读名 (2026-10-30 批次 8-N)。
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
   * 任务标题 (2026-10-30 批次 8-N, 后端 JOIN tasks 补的)。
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
 * @param token **发起人**的 token（必须是 editor 之类的非审批角色 ——
 *   理由见文件头）。
 * @param approverToken **读待批列表**用的 token（默认 admin）——
 *   ⭐ `GET /api/approvals` 要 `action:approve` 权限 ⇒ **只有审批人**能列；
 *   发起人拿自己的 token 去列会拿到 **403**
 *   （症状极像"审批单没出现"，实测 2026-12-08 转正时踩到）。
 *   ⇒ **建任务 / 跑任务**用发起人 token，**读列表**用审批人 token ——
 *   这两件事本来就不该是同一个角色。
 *
 * 流程: 建任务（派给 IT 服务台）→ 跑它 → 等审批单出现。
 * ⚠️ 跑任务要真的进 harness（LLM + 领域工具），本机降级档几十秒 ⇒ 超时给到 5 分钟。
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
      employee_id: TICKET_EMPLOYEE,
    },
  )
  if (!task?.task_id) {
    throw new Error(`建任务失败：${JSON.stringify(task)}`)
  }

  // ⭐ 跑任务（同步执行；响应即结果）。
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

  // 等审批单出现在待批列表里
  // ⭐ 读列表用**审批人**的 token（发起人没有 `action:approve` ⇒ 403）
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

/**
 * ⭐⭐ 把这条任务名下**所有**还挂着的待批单逐条拒掉（收尾用）。
 *
 * 为什么不能只拒 `fx.approvalId`（2026-12-08 转正时实测）:
 *   harness 的计划有**两步**，每一步都命中工单剧本 ⇒ **每个任务产生 2 条
 *   EXTERNAL 动作 ⇒ 2 条待批单**（标题一模一样）⇒ 只拒第一条会**留下残留**
 *   ⇒ 那条残留会一直挂在审批中心里 ⇒ 把后面所有"审批中心是空的"类断言污染掉
 *   （症状是"另一个用例红了"，真因隔了三层，极难定位）。
 *   ⇒ 收尾必须**按标题扫**：这个标题下还挂着多少条，就拒多少条。
 *
 * @param title 任务标题（后端 JOIN 出来的 task_title）
 * @returns 真的拒掉的单号（拒不掉的 — 自审批 — 由那个用例自己用另一个身份清）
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
      // 拒不掉的那条（自审批）留给造它的用例自己清 —— 这里不硬失败。
    }
  }
  return rejected
}

/**
 * ⭐⭐ 这条任务**当前还挂着**的待批审批单 id（按任务标题精确过滤）。
 *
 * 为什么必须走**接口**而不是数界面上的行：
 *   界面行数在列表刷新那一瞬可能是空的 ⇒ 拿它当循环条件会**随机早退**
 *   （早退 ⇒ 任务卡在"等审批" ⇒ 后面那条断言必红，而病因看着像产品坏了）。
 *   —— 与 `taskflow.spec.ts` 同款判据（同源，不是各写一份）。
 *
 * ⭐⭐ 为什么需要这个函数（多步 harness）：
 *   harness 的计划有多步（假 LLM 的计划是两步），每一步都可能停在风险闸上
 *   ⇒ **批准第 1 条之后，第 2 步会再停一次** ⇒ 同一个任务标题下先后出现
 *   审批单 #1、#2 ⇒ 「按标题找那一行并断言它消失」**必然不成立**。
 *   ⇒ 用例必须**逐条批**，批到「这个标题下没有待批单了」为止。
 *
 * @param title 任务标题（后端 JOIN 出来的 task_title，与界面显示的是同一个值）
 * @param approverToken 读列表用的**审批人** token（默认 admin —— `action:approve`）
 */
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
