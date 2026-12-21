/** M11 浏览器闭环：新建客户 → 释放公海 → 公海认领。 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiPost } from './api'

test.use({ storageState: AUTH_STATE_PATH })

test('客户新建、释放公海、认领完整闭环', async ({ page }) => {
  const name = `E2E 客户 ${Date.now()}`
  await page.goto('/crm/customers')
  await expect(page.getByRole('main').getByRole('heading', { name: '客户管理' })).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: /新\s*建/ }).click()
  await page.getByLabel('客户名称').fill(name)
  await page.locator('.ant-modal-footer .ant-btn-primary').click()

  const row = page.getByRole('row').filter({ hasText: name })
  await expect(row).toBeVisible({ timeout: 20_000 })
  await row.getByRole('button', { name: /释\s*放/ }).click()
  await page.locator('#pool-reason').fill('E2E 释放到公海')
  await page.locator('.ant-modal-confirm .ant-btn-primary').click()
  await expect(row).toHaveCount(0, { timeout: 20_000 })

  await page.goto('/crm/lifecycle')
  await expect(page.getByRole('main').getByRole('heading', { name: '公海与去重' })).toBeVisible({ timeout: 20_000 })
  const pooled = page.getByRole('row').filter({ hasText: name })
  await expect(pooled).toBeVisible({ timeout: 20_000 })
  await pooled.getByRole('button', { name: /认\s*领/ }).click()
  await expect(pooled).toHaveCount(0, { timeout: 20_000 })
})

test('业务智能用假 LLM 生成客户摘要并返回证据', async ({ page, request }) => {
  const name = `E2E 智能客户 ${Date.now()}`
  const customer = await apiPost<{ id: string }>(request, '/api/crm/customers', { name, level: 'A', status: 'active' })
  await page.goto('/intelligence')
  await expect(page.getByRole('main').getByRole('heading', { name: '业务智能' })).toBeVisible({ timeout: 30_000 })
  await page.getByPlaceholder('记录 ID').fill(customer.id)
  await page.getByRole('button', { name: '生成洞察' }).click()
  const result = page.locator('.ant-card').filter({ hasText: '结果' })
  await expect(result).toBeVisible({ timeout: 30_000 })
  await expect(result).not.toBeEmpty()
  await expect(page.getByText('业务智能暂不可用')).toHaveCount(0)
})
