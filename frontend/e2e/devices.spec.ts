/**
 * ============================================================
 * devices.spec.ts — 设备台账 + 设备详情抽屉（浏览器级 · S5）
 * ============================================================
 *
 * 数据来自 globalSetup 灌进**隔离库**的设备运维种子（`seed_equipment_ops`）：
 * 12 台设备 / 24 测点 / 2 天分钟读数 / 报警 / 工单 / 初始运行状态。
 *
 * 守的是 S5 新增的两个用户可见面：
 *   1. 台账表：行里有设备编号 / 名称 / 当前状态（后端真值，不是占位）。
 *   2. 点行 → 全局右抽屉 kind=`device`：基本信息 / 设备拓扑 / 测点时序 /
 *      最近告警 / 关联工单 —— 后端的 `/api/devices/{asset_no}` 真数据。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 90_000 })

test.describe('设备台账', () => {
  test('台账列出种子设备（含当前状态），点行打开设备详情抽屉', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'devices')
    await expect(page.getByRole('main').getByRole('heading', { name: '设备台账' })).toBeVisible({ timeout: 20_000 })

    // 种子里的 1 号主循环泵出现在台账里，当前状态 running（来自 ops.device_state）
    const row = page.locator('tr').filter({ hasText: 'EQ-0001' }).first()
    await expect(row, '设备台账里没有 EQ-0001 —— 种子没进隔离库?').toBeVisible({ timeout: 20_000 })
    await expect(row).toContainText('1号主循环泵')
    await expect(row).toContainText('running')

    // 点行 → 设备详情抽屉
    await row.click()
    const drawer = page.getByTestId('app-drawer-device')
    await expect(drawer).toBeVisible({ timeout: 20_000 })
    await expect(drawer).toContainText('EQ-0001')
    await expect(drawer.getByRole('heading', { name: '基本信息' })).toBeVisible()
    await expect(drawer.getByText('运行状态')).toBeVisible()
    await expect(drawer.getByRole('heading', { name: '测点时序（最近 60 点）' })).toBeVisible()
    // 测点卡：温度测点 + 单位 + 最新读数
    await expect(drawer).toContainText('EQ-0001-TEMP')
    await expect(drawer).toContainText('最新')
    // 告警与工单是后端真数据（种子为 EQ-0001 注入了活跃报警）
    await expect(drawer.getByRole('heading', { name: '最近告警' })).toBeVisible()
    await expect(drawer).toContainText('1号主循环泵轴承温度高')
    await expect(drawer.getByRole('heading', { name: '关联工单' })).toBeVisible()
  })

  test('关键度筛选走服务端过滤（只留 A 类）', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'devices')
    await expect(page.locator('tr').filter({ hasText: 'EQ-0001' }).first()).toBeVisible({
      timeout: 20_000,
    })

    // 关键度 Select → 选 A 类
    await page.getByLabel('关键度筛选').first().click()
    await page.locator('.ant-select-item-option').filter({ hasText: 'A 类' }).first().click()

    // A 类里的设备在；C 类（EQ-0008 2号板式换热器）不在
    await expect(page.locator('tr').filter({ hasText: 'EQ-0001' }).first()).toBeVisible({
      timeout: 20_000,
    })
    await expect(page.locator('tr').filter({ hasText: 'EQ-0008' })).toHaveCount(0)
  })
})
