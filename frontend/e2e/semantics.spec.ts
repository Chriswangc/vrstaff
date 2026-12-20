/**
 * ============================================================
 * semantics.spec.ts — 语义页：机理规则 / AO 离线初稿导入（浏览器级 · S5）
 * ============================================================
 *
 * 1. 机理规则页：阈值与公式 / 故障树计数来自后端 `/api/mechanism`（确定性文件加载）。
 * 2. AO 离线初稿导入页：
 *      · 挂载时**不**自动调用 AO（空态明说"不会自动调用"）；
 *      · 隔离后端没配 AO（`AO_BASE_URL` 为空）⇒ 点「发起初稿导入」返回
 *        **503 `ontology_not_configured`** ⇒ 页面如实显示错误，不冒充成功、
 *        不覆盖正式契约。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiGet } from './api'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 90_000 })

interface MechanismPayload {
  configured: boolean
  mechanisms: unknown[]
  fault_trees: unknown[]
}

test.describe('机理规则', () => {
  test('规则与故障树计数来自后端真值', async ({ page, request }) => {
    const mech = await apiGet<MechanismPayload>(request, '/api/mechanism')
    expect(mech.configured, '激活包没有配置 mechanism.yaml —— 语义页无从展示').toBe(true)

    await page.goto('/')
    await gotoView(page, 'mechanism')
    await expect(page.getByTestId('ui-page-header').getByRole('heading', { name: '机理规则' })).toBeVisible({ timeout: 20_000 })
    await expect(
      page.getByRole('tab', { name: `阈值与公式 (${mech.mechanisms.length})` }),
    ).toBeVisible()
    await expect(page.getByRole('tab', { name: `故障树 (${mech.fault_trees.length})` })).toBeVisible()
  })
})

test.describe('AO 离线初稿导入', () => {
  test('不自动调用 AO；隔离后端未配置 AO ⇒ 点击后如实显示 503 错误', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'draft-import')
    await expect(page.getByTestId('ui-page-header').getByRole('heading', { name: 'AO 离线初稿导入' })).toBeVisible({
      timeout: 20_000,
    })
    await expect(page.getByText(/不会自动调用 AO/)).toBeVisible()
    await expect(page.getByTestId('draft-import-error')).toHaveCount(0)

    await page.getByRole('button', { name: /发起初稿导入/ }).click()
    const err = page.getByTestId('draft-import-error')
    await expect(err).toBeVisible({ timeout: 20_000 })
    await expect(err).toContainText(/未配置|ontology_not_configured|AO/)
  })
})
