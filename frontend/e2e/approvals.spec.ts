/**
 * ============================================================
 * approvals.spec.ts — 审批中心 · 闭环（浏览器级 · S5 适配 equipment_ops）
 * ============================================================
 *
 * 守安全承诺："干了要审批, 批完它自己接着干完" —— 而且**没批就绝对没干**。
 *
 * 链路（全部真实）：
 *   editor 建任务（带工单口令）→ 真 harness → 真领域工具 `create_work_order`
 *   → ActionBus 风险闸（EXTERNAL + approval required）→ 待批单
 *   → admin 在**审批中心页面**点「批准」→ 审批定案 → 恢复驱动 → 任务收敛 DONE
 *
 * ⚠️ 发起人必须是 editor（admin 不能自批自己的动作 —— 后端会 403 且不消耗审批单）。
 * ⚠️ 多步 harness：批准第 1 条之后可能有第 2 条 ⇒ 逐条批到该标题下没有 pending。
 * ⚠️ 收尾：按标题拒掉残留待批单（清场，不给后面用例留污染）。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiGet, apiPost } from './api'
import { createPendingApproval, pendingApprovalIds, rejectPendingByTitle } from './approvalFixtures'
import { makeEditor } from './roles'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

test.describe('审批中心 · 批准闭环', () => {
  test('待批单出现在审批中心 → 页面点「批准」→ 逐条批完 → 任务收敛到 DONE', async ({
    page,
    request,
  }) => {
    await page.goto('/')
    await expect(page.getByTestId('app-sidebar')).toBeVisible({ timeout: 30_000 })
    const editor = await makeEditor(request, page)

    const title = `E2E 审批闭环 ${Date.now()}`
    let fx: Awaited<ReturnType<typeof createPendingApproval>> | null = null
    try {
      fx = await createPendingApproval(request, { token: editor.token, title })

      // 打开审批中心（admin 有 action:approve）
      await gotoView(page, 'approvals')

      const row = page.locator('tr').filter({ hasText: title }).first()
      await expect(row, '待批单没有出现在审批中心').toBeVisible({ timeout: 30_000 })
      await expect(row).toContainText(editor.name)

      // 页面点「批准」（aria-label="批准"）
      await row.getByLabel('批准').click()

      // 服务端定案：这一条不再挂着（可能转成 approved，或又生成下一步的待批单）
      await expect
        .poll(async () => (await pendingApprovalIds(request, title)).includes(fx!.approvalId), {
          timeout: 30_000,
          intervals: [500],
          message: '点了批准后审批单仍挂着 —— 审批没定案',
        })
        .toBe(false)

      // 多步 harness：批准后恢复驱动是**异步**的，下一步的待批单在之后才落库
      // ⇒ 「取待批单并批准」必须与「等 DONE」放在**同一个轮询**里（先取一次就 break 会漏掉第 2 条）。
      await expect
        .poll(
          async () => {
            const ids = await pendingApprovalIds(request, title)
            for (const id of ids) {
              await apiPost(request, `/api/approvals/${id}`, { approve: true, note: 'e2e 继续批准' })
            }
            return (await apiGet<{ status: string }>(request, `/api/tasks/${fx!.taskId}`)).status
          },
          { timeout: 180_000, intervals: [1500], message: '批准后任务没有收敛到 DONE' },
        )
        .toBe('DONE')

      // 效果层核对：动作账本里该任务的工单工具真的 EXECUTED（不是只"批过"）
      const actions = await apiGet<{ tool_name: string; status: string }[]>(
        request,
        `/api/tasks/${fx.taskId}/actions`,
      )
      const executed = (actions ?? []).find(
        (a) => a.tool_name === 'create_work_order' && a.status === 'EXECUTED',
      )
      expect(executed, '批准后工单动作没有 EXECUTED —— "批完它自己接着干完"没成立').toBeTruthy()
    } finally {
      await rejectPendingByTitle(request, title)
    }
  })
})
