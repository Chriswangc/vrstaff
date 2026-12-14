/**
 * ============================================================
 * narrowRail.spec.ts — 窄屏覆盖层左栏 · 抽屉让位 · FAB 避让
 * ============================================================
 *
 * ⭐ 对应 2026-11-19 批次 UX-v2 的三条浏览器级验收:
 *
 *   1. ⭐⭐⭐ **F-01 窄屏策略**: 视口 <768px 时左栏改成**覆盖层抽屉**,
 *      顶栏出汉堡入口, 画布占满 100vw。
 *      验收线: 375px 下主画布可见宽度 ≥ 视口宽 − 32px (= 343px)。
 *      (此前左栏常驻 260px ⇒ 画布只剩 115px。)
 *
 *   2. ⭐⭐⭐ **F-02 抽屉让位**: 切画布时若右抽屉开着则关闭。
 *      (此前 70vw 的知识图谱抽屉开着就一直开着, 把画布盖住 ⇒
 *       用户点了左栏"像没反应"。)
 *
 *   3. ⭐⭐ **P0-4 通知 FAB 避让发送键**: 1280px 下 FAB 与对话输入框
 *      的发送按钮**重叠面积 = 0** (此前 896px² ⇒ 发送键点不到)。
 *
 * ⚠️ 断言纪律 (AGENTS.md §51):
 *   · 断言**几何关系**, 不写死业务文案;
 *   · 几何断言用 **poll** 等动画落位, 不量中间帧;
 *   · 不用 .first() 糊选择器。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoChat, gotoModule, openSettings } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

/** 两矩形的重叠面积 (px²)。不相交 = 0。 */
function overlapArea(
  a: { x: number; y: number; width: number; height: number },
  b: { x: number; y: number; width: number; height: number },
): number {
  const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x)
  const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y)
  return w > 0 && h > 0 ? w * h : 0
}

// ============================================================
// 一、窄屏 (F-01)
// ============================================================

test.describe('窄屏 · 左栏让位 (浏览器级)', () => {
  test.beforeEach(async ({ page }) => {
    // ⚠️ 必须在**加载之前**改视口 —— 窄屏判定读的是首帧的 window.innerWidth
    await page.setViewportSize({ width: 375, height: 812 })
    await page.goto('/')
  })

  test('⭐⭐⭐ 画布占满视口 (≥ 视口宽 − 32px), 左栏不再常驻占位', async ({ page }) => {
    const content = page.locator('.ant-layout-content').first()
    await expect(content).toBeVisible({ timeout: 20_000 })

    const vp = page.viewportSize()!
    const box = await content.boundingBox()
    expect(box, '主画布没有布局盒').toBeTruthy()
    expect(
      box!.width,
      `主画布只有 ${box!.width}px (视口 ${vp.width}px) ⇒ 验收线是 ${vp.width - 32}px`,
    ).toBeGreaterThanOrEqual(vp.width - 32)
  })

  test('⭐⭐ 顶栏出汉堡入口, 唤出后左栏以**覆盖层**出现且不挤压画布', async ({ page }) => {
    const menu = page.getByTestId('topnav-menu')
    await expect(menu, '窄屏顶栏没有汉堡入口 ⇒ 左栏无从唤出').toBeVisible({ timeout: 20_000 })

    const content = page.locator('.ant-layout-content').first()
    await expect(content).toBeVisible()
    const before = await content.boundingBox()

    await menu.click()

    // 覆盖层出现
    const rail = page.getByTestId('module-rail')
    await expect(rail).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('module-rail-scrim')).toBeVisible()

    // ⭐ 画布**不位移** (覆盖层是 fixed, 不挤压文档流)
    const after = await content.boundingBox()
    expect(
      Math.abs(after!.width - before!.width),
      `唤出覆盖层后画布宽度变了 (${before!.width} → ${after!.width}) ⇒ 覆盖层在挤压画布`,
    ).toBeLessThanOrEqual(1)
  })

  test('⭐⭐ 覆盖层里点一个画布入口 ⇒ 左栏自动收起', async ({ page }) => {
    const menu = page.getByTestId('topnav-menu')
    await expect(menu).toBeVisible({ timeout: 20_000 })
    await menu.click()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 10_000 })

    await page.getByTestId('rail-settings').click()

    // 覆盖层收起 (遮罩退场 + 左栏滑出视口) 且画布切到设置页
    await expect(page.getByTestId('module-rail-scrim')).toHaveCount(0, { timeout: 10_000 })
    await expect(page.getByTestId('module-rail')).toBeHidden({ timeout: 10_000 })
    await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 10_000 })
  })

  test('⭐⭐ 可达性并集在窄屏下**不减少** (双模块可切换 + 设置页承载知识库侧其余功能)', async ({ page }) => {
    const menu = page.getByTestId('topnav-menu')
    const rail = page.getByTestId('module-rail')
    await expect(menu).toBeVisible({ timeout: 20_000 })
    await menu.click()
    await expect(rail).toBeVisible({ timeout: 10_000 })

    // 顶部模块切换器 (知识库 / 虚拟员工并列) + 知识库左栏: 会话（对话管理）+ 设置
    await expect(page.getByTestId('module-switch-knowledge')).toBeVisible()
    await expect(page.getByTestId('module-switch-workforce')).toBeVisible()
    await expect(page.getByTestId('rail-group-会话')).toBeVisible()
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible()
    await expect(page.getByTestId('rail-settings')).toBeVisible()
    await expect(page.getByTestId('rail-view-chat')).toHaveCount(0)

    // 点设置 ⇒ 覆盖层收起, 设置页在画布里
    await page.getByTestId('rail-settings').click()
    await expect(page.getByTestId('module-rail-scrim')).toHaveCount(0, { timeout: 10_000 })
    await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 10_000 })

    // 知识库侧其余入口在设置页里 (文档与图谱/本体/系统)
    await expect(page.getByTestId('rail-document-manager')).toBeVisible()
    await expect(page.getByTestId('rail-graph')).toBeVisible()
    await expect(page.getByTestId('settings-entry-ontology')).toBeVisible()
    await expect(page.getByTestId('settings-entry-extensions')).toBeVisible()
    await expect(page.getByTestId('settings-entry-admin')).toBeVisible()

    // 虚拟员工是并列模块: 从覆盖层顶部切过去, 自己的导航分组都在
    await menu.click()
    await expect(rail).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('module-switch-workforce').click()
    // 切模块会收起覆盖层 ⇒ 需要时再唤出
    if (!(await rail.isVisible().catch(() => false))) {
      await menu.click()
    }
    await expect(rail).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('rail-office')).toBeVisible()
    await expect(page.getByTestId('rail-chief')).toBeVisible()
    await expect(page.getByTestId('rail-employees')).toBeVisible()
    await expect(page.getByTestId('rail-view-orchestration')).toBeVisible()
    await expect(page.getByTestId('rail-view-approvals')).toBeVisible()
    await expect(page.getByTestId('rail-view-observability')).toBeVisible()
  })

  test('⭐⭐⭐ 左栏底部设置入口在**视口内**(左栏内部滚动, 设置入口不被顶出去)', async ({ page }) => {
    const menu = page.getByTestId('topnav-menu')
    await expect(menu).toBeVisible({ timeout: 20_000 })
    await menu.click()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 10_000 })

    // ⚠️ 只断言"元素存在"是**弱判据**: 它被祖先的 overflow:hidden 裁掉时
    //   Playwright 仍然认为它"可见" ⇒ 必须量它**是否落在视口内**。
    const settings = page.getByTestId('rail-settings')
    await expect(settings).toBeVisible()
    const vp = page.viewportSize()!
    const box = await settings.boundingBox()
    expect(box, '设置入口没有布局盒').toBeTruthy()
    expect(
      box!.y + box!.height,
      `设置入口底边 ${box!.y + box!.height}px 超出视口高 ${vp.height}px ⇒ 窄屏下少了一路入口`,
    ).toBeLessThanOrEqual(vp.height)
  })
})

// ============================================================
// 二、抽屉让位 (F-02)
// ============================================================

test.describe('切画布 ⇒ 抽屉让位 (浏览器级)', () => {
  test('⭐⭐⭐ 知识图谱抽屉开着时点画布入口 ⇒ 抽屉关闭, 画布可见', async ({ page }) => {
    await page.goto('/')
    // ⭐ 2026-12-15: 知识图谱入口收在设置页里 ⇒ 先进设置页再开图谱抽屉
    await openSettings(page)

    await page.getByTestId('rail-graph').click()
    const drawer = page.getByTestId('app-drawer-graph')
    await expect(drawer).toBeVisible({ timeout: 20_000 })

    // ⭐ 切画布 ⇒ 抽屉必须让位 (此前它一直开着, 把画布盖掉)
    await gotoChat(page)

    await expect(
      page.getByTestId('app-drawer-graph'),
      '切画布后抽屉还开着 ⇒ 画布被 70vw 的浮层盖住(用户点了左栏像没反应)',
    ).toHaveCount(0, { timeout: 10_000 })
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
  })

  test('⭐ 通知抽屉开着时切画布 ⇒ 通知抽屉也关闭', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('message-dock-fab').click()
    await expect(page.getByTestId('app-drawer-notification')).toBeVisible({ timeout: 10_000 })

    await page.getByTestId('rail-settings').click()

    await expect(page.getByTestId('app-drawer-notification')).toHaveCount(0, { timeout: 10_000 })
    await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 20_000 })
  })
})

// ============================================================
// 三、左栏密度: 条目文字左缘收敛成**一条轴** (F-03 / P0-1)
// ============================================================

test.describe('左栏密度 · 一条对齐轴 (浏览器级)', () => {
  test('⭐⭐⭐ 所有左栏条目的文字左缘**完全相同** (此前 18 / 38 / 46 三条)', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')
    await gotoModule(page, 'workforce')
    // 名册出来才有"头像条目"(此前头像 20px ⇒ 文字左缘多出 8px)
    await expect(page.getByTestId('rail-employees')).toBeVisible({ timeout: 20_000 })

    const edges = await page.evaluate(() =>
      Array.from(document.querySelectorAll('.rail-item-label')).map((el) =>
        Math.round(el.getBoundingClientRect().left),
      ),
    )

    expect(edges.length, '左栏里没量到条目文字').toBeGreaterThan(3)
    const distinct = [...new Set(edges)]
    expect(
      distinct.length,
      `左栏出现 ${distinct.length} 条文字左缘 (${edges.join(', ')}) ⇒ 对齐轴没收敛`,
    ).toBe(1)
    // 目标轴 = 边框(2) + 内边距(12) + 图标槽(16) + 间距(8) = 38px
    expect(edges[0], `文字左缘 ${edges[0]}px, 目标是 38px`).toBe(38)
  })
})

// ============================================================
// 四、左栏底部设置区可达 (设计 G-3 · flex 链修复)
// ============================================================

test.describe('左栏设置区 · 不被顶出视口 (浏览器级)', () => {
  test('⭐⭐⭐ 设置页(内容很长)下, 左栏设置入口仍在视口内', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await openSettings(page)

    // ⚠️ "元素存在"是弱判据 (被 overflow:hidden 裁掉时 Playwright 仍说可见)
    //   ⇒ 必须量它**是否落在视口内**。
    const settings = page.getByTestId('rail-settings')
    await expect(settings).toBeVisible({ timeout: 20_000 })
    const vp = page.viewportSize()!
    const box = await settings.boundingBox()
    expect(box, '设置入口没有布局盒').toBeTruthy()
    expect(
      box!.y + box!.height,
      `设置入口底边 ${box!.y + box!.height}px 超出视口高 ${vp.height}px ⇒ ` +
        '左栏的 flex 链又断了(内容把 body 撑高, 设置入口被顶出视口)',
    ).toBeLessThanOrEqual(vp.height)
  })
})

// ============================================================
// 四、通知 FAB 避让发送键 (P0-4)
// ============================================================
test.describe('通知 FAB · 不许压住发送键 (浏览器级)', () => {
  test('⭐⭐⭐ 1280px 下 FAB 与发送按钮重叠面积 = 0', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')

    const fab = page.getByTestId('message-dock-fab')
    await expect(fab).toBeVisible({ timeout: 20_000 })

    // ⭐ 对话输入框里的动作按钮(发送键)。用**全部**动作按钮而不是某一个:
    //   库内部位随时可能变 ⇒ 守的是"FAB 不许压住输入区的任何按钮"。
    const senderButtons = page.locator('.ant-sender-actions-btn')
    await expect
      .poll(async () => senderButtons.count(), { timeout: 20_000 })
      .toBeGreaterThan(0)

    const count = await senderButtons.count()
    for (let i = 0; i < count; i++) {
      const fabBox = await fab.boundingBox()
      const btnBox = await senderButtons.nth(i).boundingBox()
      expect(fabBox, 'FAB 没有布局盒').toBeTruthy()
      expect(btnBox, '发送键没有布局盒').toBeTruthy()
      const area = overlapArea(fabBox!, btnBox!)
      expect(
        area,
        `FAB 与发送键重叠 ${area}px² ⇒ 发送键点不到(此前实测 896px²)`,
      ).toBe(0)
    }
  })
})
