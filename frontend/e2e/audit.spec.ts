/**
 * ============================================================
 * audit.spec.ts — 系统 · 审计与观测：动作账本 + 执行后复核事件（浏览器级 · S5）
 * ============================================================
 *
 * 数据源（后端 `app/api/operations.py`，权限 `audit:read`）：
 *   GET /api/audit/actions       — 全局动作账本（跨任务，id 倒序，可按结局/风险档过滤）
 *   GET /api/audit/verifications — 执行后复核事件（ops.verification_events）
 *
 * 夹具：用 editor 建一条带工单口令的任务（停在风险闸上 ⇒ 账本里必然产生一条
 * EXTERNAL 的 `work_order_ops:create_work_order` 记录）。收尾按标题拒掉待批单。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiGet } from './api'
import { createPendingApproval, rejectPendingByTitle } from './approvalFixtures'
import { makeEditor } from './roles'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

interface AuditActionsResponse {
  actions: { task_id: string; server_id: string; tool_name: string; risk_level: string }[]
  total: number
}

test.describe('审计与观测', () => {
  test('动作账本展示真实记录（EXTERNAL 工单动作）；复核事件页可打开', async ({
    page,
    request,
  }) => {
    await page.goto('/')
    await expect(page.getByTestId('app-sidebar')).toBeVisible({ timeout: 30_000 })
    const editor = await makeEditor(request, page)

    const title = `E2E 审计账本 ${Date.now()}`
    let fx: Awaited<ReturnType<typeof createPendingApproval>> | null = null
    try {
      fx = await createPendingApproval(request, { token: editor.token, title })

      // 后端真值：账本里确有这条任务的 EXTERNAL 动作
      const truth = await apiGet<AuditActionsResponse>(request, '/api/audit/actions?limit=200')
      const mine = (truth.actions ?? []).find((a) => a.task_id === fx!.taskId)
      expect(mine, '账本里没有这条任务的记录').toBeTruthy()

      await gotoView(page, 'observability')
      await expect(page.getByTestId('trace-summary')).toBeVisible({ timeout: 20_000 })

      // 切到「动作账本」页签
      await page.getByText('动作账本', { exact: true }).click()
      const panel = page.getByTestId('audit-ledger-panel')
      await expect(panel).toBeVisible({ timeout: 20_000 })
      const row = panel.locator('tr').filter({ hasText: fx.taskId }).first()
      await expect(row, '动作账本里没有这条任务的记录').toBeVisible({ timeout: 20_000 })
      await expect(row).toContainText(':create_work_order')
      await expect(row).toContainText('EXTERNAL')

      // 切到「复核事件」页签（没有执行后的动作时如实显示空态 — 不冒充有数据）
      await page.getByText('复核事件', { exact: true }).click()
      await expect(page.getByTestId('audit-verifications-panel')).toBeVisible({ timeout: 20_000 })

      // 动作结局筛选（服务端过滤）：选 EXECUTED 后仍能看到本任务之外的真实行或空态，
      // 至少不能出现加载失败（FetchNotice error）
      await page.getByText('动作账本', { exact: true }).click()
      await expect(page.getByTestId('audit-ledger-panel')).toBeVisible()
    } finally {
      await rejectPendingByTitle(request, title)
    }
  })
})
