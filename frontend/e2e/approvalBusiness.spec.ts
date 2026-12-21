/** M13 浏览器闭环：报价提交 → 另一管理员在待审批可见 → 通过后报价状态变化。 */

import { expect, test } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiGet, apiPost } from './api'
import { freshContext, loginAs } from './roles'

test.use({ storageState: AUTH_STATE_PATH })

test('报价提交审批、另一管理员通过、业务状态联动', async ({ browser, page, request }) => {
  const title = `E2E 报价 ${Date.now()}`
  const quote = await apiPost<{ id: string }>(request, '/api/finance/quotes', { title, amount: 16800, currency: 'CNY' })

  await page.goto('/finance/quotes')
  const quoteRow = page.getByRole('row').filter({ hasText: title })
  await expect(quoteRow).toBeVisible({ timeout: 30_000 })
  await quoteRow.getByRole('button', { name: '提交审批' }).click()
  await expect.poll(async () => (await apiGet<{ status: string }>(request, `/api/finance/quotes/${quote.id}`)).status, { timeout: 20_000 }).toBe('pending')

  const username = `approver_${Date.now()}`
  const created = await apiPost<{ initial_password: string }>(request, '/api/admin/users', {
    username,
    role_ids: ['role_admin'],
    must_change_password: false,
  })
  const { ctx: context, page: approver } = await freshContext(browser, test.info().project.use.baseURL)
  try {
    await approver.goto('/login')
    await loginAs(approver, username, created.initial_password)
    await approver.goto('/approvals/inbox')
    await expect(approver.getByRole('main').getByRole('heading', { name: '审批中心' })).toBeVisible({ timeout: 30_000 })
    const approvalRow = approver.getByRole('row').filter({ hasText: title })
    await expect(approvalRow).toBeVisible({ timeout: 20_000 })
    await approvalRow.getByRole('button', { name: /通\s*过/ }).click()
    await expect.poll(async () => (await apiGet<{ status: string }>(request, `/api/finance/quotes/${quote.id}`)).status, { timeout: 20_000 }).toBe('approved')
  } finally {
    await context.close()
  }
})
