/**
 * ============================================================
 * taskActionScope.spec.ts — 任务台「动作账本」面板的浏览器级回归
 *                            (2026-11-01, 批次 8-X)
 * ============================================================
 *
 * ⭐⭐⭐ 为什么 8-X 的浏览器级只覆盖**这一条**:
 *
 *   8-X 修的是**失败路径**与**竞态**:
 *     · 明细取不到 ⇒ 界面说「取不到」(失败路径)
 *     · 恢复执行失败 ⇒ 界面说「没跑起来」(失败路径)
 *     · 任务不存在 ⇒ 404(失败路径)
 *     · 过期审批单 ⇒ 不计入待批(后端口径)
 *     · 账本串台 ⇒ 乱序响应(竞态)
 *
 *   ⇒ 这些在**真实浏览器**里要么造不出来(真后端不会失败),
 *     要么造出来只能靠时序(⇒ flaky, 而 flaky 的断言等于没有断言),
 *     要么需要"两个任务有**可区分**的动作内容"(⇒ 假 LLM 是确定性的, 造不出来)。
 *   ⇒ 所以**性质**由 vitest 层承担(可控 mock + 可控 deferred ⇒ 完全确定),
 *     浏览器级承担的是**回归**: 8-X 重构了动作账本面板的渲染分支
 *     (相位判定 + FetchNotice + 空态), 必须证明**正常路径**没被改坏。
 *
 * ⭐⭐ 本条用例断言的是**两个独立来源**:
 *   界面上账本的行数  vs  后端 `/api/tasks/{id}/actions` 的行数。
 *   ⇒ 只看界面 ⇒ "空面板"与"这个任务没有动作"分不开;
 *   ⇒ 只看后端 ⇒ 界面没渲染出来也会绿。
 *
 * ⚠️⚠️⚠️ 2026-11-01 批次 8-X 复盘实测: 夹具的发起人**必须是 editor**。
 *
 *   本文件原来用 **admin** 建任务 ⇒ 审批单的 requested_by = admin
 *   ⇒ 而自审批**连拒绝都拦**(app/tasks/approval.py::self_approval_denied)
 *   ⇒ admin 自己永远批不掉它 ⇒ 那条待办会**永远挂着**在审批中心里
 *   ⇒ 后面任何"审批中心是空的"断言**永远不成立**
 *   ⇒ 红在**另一个**用例上(taskflow.spec.ts), 与病因隔了三层, 极难定位。
 *
 *   ⇒ 现在: **editor 发起 / admin 审批**(执行与审批分离), 并且**收尾拒掉**
 *     自己造的那条单子(与 approvals.spec.ts 同款纪律)。
 *   ⇒ `makeEditor` 住在 roles.ts(只此一份, 别再各抄一遍)。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { makeEditor } from './roles'
import { apiPostWithToken, adminToken } from './api'
import { createPendingApproval, taskActions } from './approvalFixtures'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

/**
 * 本条用例造出来的审批单 —— 收尾时拒掉。
 *
 * ⚠️ 为什么必须收尾: 一条**永远批不掉**的待办会一直挂在审批中心里,
 *   于是"审批中心是空的"那类断言全部变红 —— 而症状是"另一个用例红了",
 *   与真正的病因(这里留了张单子)隔了三层, 极难定位。
 *   (仓库既有约定见 e2e/approvals.spec.ts 的同款 afterEach。)
 */
let createdApprovalId: number | null = null

test.afterEach(async ({ request }) => {
  if (createdApprovalId === null) return
  const id = createdApprovalId
  createdApprovalId = null
  await apiPostWithToken(
    request,
    `/api/approvals/${id}`,
    adminToken(),
    { approve: false, note: 'E2E 收尾清理' },
  ).catch(() => undefined)
})

test.describe('任务台 · 动作账本面板 (8-X)', () => {
  test('⭐⭐⭐ 选中任务 ⇒ 动作账本显示**那个任务**的真动作行(界面与后端两个来源对得上)', async ({
    page,
    request,
  }) => {
    // ⚠️ 2026-12-07 切片 2 · 2e-3: 停用 —— 审批夹具造不出来
    //   （四个演示 MCP server 已删 ⇒ 当前包没有 EXTERNAL 档工具 ⇒ 没有动作会卡在风险闸上）。
    //   ⇒ 切片 3 用「包自带写工具」重写夹具后, 把这一行删掉即可。
    //   ⚠️ skip ≠ 通过: 在那之前, 这条浏览器级回归是**没有覆盖**的。
    test.skip(true, '切片 3: 审批夹具已按「包自带写工具」(IT 工单, EXTERNAL 档) 重写, 但本机未跑完整栈 ⇒ 这条浏览器级回归**仍未验证**（skip ≠ 通过）')
    await page.goto('/')

    // ── 1) 造一条**真的停在风险闸上**的任务 ──────────────────────────
    // ⚠️ 发起人必须是 editor(理由见文件头): admin 建的 ⇒ 那条待办永远批不掉。
    const editor = await makeEditor(request, page)
    const title = `E2E 8-X 动作账本 ${Date.now()}`
    const fx = await createPendingApproval(request, { token: editor.token, title })
    createdApprovalId = fx.approvalId

    // ── 2) 后端账本(第二个独立来源) ────────────────────────────────
    const backendRows = await taskActions(request, fx.taskId)
    expect(
      backendRows.length,
      '后端说这个任务没有动作 —— 那这条用例就证明不了"账本面板"什么',
    ).toBeGreaterThan(0)
    expect(
      backendRows.every((r) => r.task_id === fx.taskId),
      '后端返回的动作行里有别的任务的行 ⇒ 审计数据本身就已经串了',
    ).toBe(true)

    // ── 3) 开任务台, 点那一行 ───────────────────────────────────────
    await gotoView(page, 'tasks')
    const row = page.getByRole('row').filter({ hasText: title })
    await row.first().waitFor({ state: 'visible', timeout: 60_000 })
    await row.first().click()

    // ── 4) 面板标题必须是**那个任务**(标题来自任务表, 账本来自接口) ───────
    const ledger = page.locator('.ant-card', { hasText: '动作账本' })
    await expect(
      ledger.getByText(`动作账本 — ${title}`),
      '动作账本面板的标题不是所选任务 ⇒ 面板与选中态已经串了',
    ).toBeVisible({ timeout: 60_000 })

    // ── 5) 账本里的行数必须与后端一致(两个独立来源) ─────────────────────
    // ⚠️ 作用域必须收窄到**表格**: 卡片里还有一张 antd <Descriptions>,
    //   它自己也渲染 <tbody><tr> ⇒ 用 `tbody tr` 会把描述行一起数进去
    //   (8-X 实测: 期望 1 行却数到 2 行 ⇒ Descriptions 的那一行)。
    await expect(
      ledger.locator('.ant-table tbody tr'),
      '账本面板的行数与后端给的行数对不上 ⇒ 界面显示的不是这个任务的账本',
    ).toHaveCount(backendRows.length, { timeout: 60_000 })

    // ── 6) 有动作时不许出现空态断言 ─────────────────────────────────────
    await expect(
      ledger.getByText('该任务尚未执行任何动作'),
      '这个任务明明有动作, 面板却说它没有 ⇒ 界面在断言一件假的事',
    ).toHaveCount(0)
  })
})
