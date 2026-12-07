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
 *   · 业务系统自己: ~~财务 MCP server 的状态文件~~
 *     ⚠️⚠️ **2026-12-07 切片 2 · 2e-3: 这个证据源已随删除清单退场**
 *     （演示 finance MCP server 与它的状态文件一起删了 ——
 *      「写死的岗位专属工具」与「写死的员工美术资产」是同一种病）。
 *     ⇒ 下面的 `readFinanceReimbursements()` **必须抛错**, 不能回空集合 ——
 *       回空集合 = 「业务系统里一张单子都没有」⇒ 断言会**假绿**。
 *     ⇒ 浏览器级审批回归在**切片 3** 用「包自带写工具」重写时再回来。
 *   · 后端 API: /api/tasks/{id}/actions (动作账本)
 *   · 界面: 审批中心 / 任务台的动作账本
 */

import type { APIRequestContext } from '@playwright/test'
import { apiGet } from './api'

/**
 * ⚠️⚠️ **效果层证据源已随 2e-3 删除**（切片 2 · 2e-3）。
 *
 * 原来这里读的是「财务 MCP server 写的那个状态文件」——
 * 演示 finance MCP server 写的状态文件，是「动作真的执行了」的**效果层**证据。
 * 那四个演示 MCP server 已随规约的删除清单退场（它们是「写死的岗位专属工具」）。
 *
 * ⭐ 为什么这里**抛错**而不是回空集合:
 *   回空集合 = 「业务系统里一张单子都没有」⇒ 断言会**假绿**
 *   （"批前没执行"与"证据源没了"看起来一模一样）⇒ 那正是最坏的失败方式。
 *   ⇒ 宁可炸：谁把它重新启用，谁就会立刻看到「证据源不存在」。
 */
export function readFinanceReimbursements(): Record<string, Reimbursement> {
  throw new Error(
    '效果层证据源不存在：演示财务 MCP server 及其状态文件已随切片 2 · 2e-3 删除。' +
      '⇒ 浏览器级审批回归要等切片 3 用「包自带写工具」重写（造得出 EXTERNAL 档动作）才能恢复。',
  )
}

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
 *
 * ⚠️⚠️ **2026-12-07 切片 2 · 2e-3: 这条夹具当前**造不出来** ⇒ 直接抛错。**
 *   「停在风险闸上」要求一条 **EXTERNAL 档**动作（对外副作用 ⇒ 必审批）。
 *   四个演示 MCP server（finance/hr/sales/ops）已随删除清单退场,
 *   当前包（it_support / hr）只有 READ 档的 it_forensics ⇒
 *   **没有任何 EXTERNAL 档工具** ⇒ 这条夹具没有对象。
 *   ⭐ 抛错而不是「造一条假的」: 假动作会让「审批链断了」这条性质**假绿**。
 *   ⇒ 切片 3（审批链 + 包自带写工具）回来后, 这条夹具按包里的 EXTERNAL
 *     工具重写, 上面那份 goal/employee 也要一起换（'finance' 岗位已不存在）。
 */
export async function createPendingApproval(
  request: APIRequestContext,
  opts: { token: string; title: string },
): Promise<PendingApproval> {
  throw new Error(
    '审批夹具当前造不出来：切片 2 · 2e-3 删掉了四个演示 MCP server, ' +
      '当前包里没有任何 EXTERNAL 档工具 ⇒ 没有动作会卡在风险闸上。' +
      '⇒ 浏览器级审批回归等切片 3 用「包自带写工具」重写后再启用。',
  )
}
