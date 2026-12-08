/**
 * ============================================================
 * drawerContract.spec.ts — 抽屉家族的**浏览器级**契约 (2026-10-31 批次 8-W)
 * ============================================================
 *
 * ⭐ 为什么单测不够, 要在浏览器里再钉一遍:
 *   drawerFamily.test.tsx 守的是"源码里写了 mask={false}"(机制 + 静态扫描),
 *   而用户真正遇到的是"遮罩**真的**把左栏点不动了"、
 *   "抽屉**真的**被推出了视口"、"抽屉**真的**是瞬间消失的"。
 *   ⇒ 这三条只能由**真实浏览器**回答。
 *
 * ⭐ 本文件钉的四条:
 *   ① 非模态: 抽屉开着时左栏照样能点 (遮罩不许把"切模块"堵死)
 *   ② 响应式: 窄视口下抽屉**完整落在视口内** (不许写死 px)
 *   ③ 关闭是"关闭"不是"卸载": 点 X 之后抽屉**还在滑出去** (退出动画)
 *   ④ 换人显示的是那个人: 抽屉非模态 ⇒ 画布仍可点 ⇒ 换人不能留旧数据
 *
 * ⚠️ 断言纪律 (AGENTS.md §51):
 *   · 不写死业务文案 —— 断言**结构/几何/可见性**, 不写死某句话;
 *   · 断言"看不见"而不是"不存在" (除非元素确实被移出 DOM);
 *   · 定位器**限定在容器里** —— 同一个标记可能在页面上出现多处;
 *   · 几何断言用 **poll** 等动画落位, 不量中间帧。
 */

import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import { gotoView } from './nav'
import { AUTH_STATE_PATH } from './authState'

// ⭐⭐⭐ 8-W 实测踩到: **必须带登录态** —— 漏了它, 页面停在登录页,
//   左栏压根不渲染 ⇒ 所有"点左栏入口"的用例都在第一步超时
//   (症状: waiting for getByTestId('rail-settings-extensions') to be visible)。
//   ⇒ 与 extensions.spec.ts / fetchState.spec.ts 同款: `test.use({ storageState })`。
test.use({ storageState: AUTH_STATE_PATH })

/** 拓展页(设置区)。 */
async function openExtensions(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'extensions')
  await expect(page.locator('.ant-table').first()).toBeVisible({ timeout: 20_000 })
}

/** 虚拟办公室(画布)。 */
async function openOffice(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'office')
  await expect(page.getByTestId('office-page')).toBeVisible({ timeout: 30_000 })
}

/**
 * 打开拓展页「检测」抽屉 —— 这是**唯一**一个不走全局抽屉 store 的
 * 独立抽屉外壳 (ExtensionManager 自己的 <Drawer>)。
 *
 * ⭐ 切片 2 · 2d: 拓展页改**只读清单** ⇒ 行里没有 demo server 了；
 *   清单 = **包里声明的 server**（默认 IT 包 ⇒ IT 取证工具）。
 */
async function openDetectionDrawer(page: Page): Promise<void> {
  await openExtensions(page)
  const row = page.getByRole('row').filter({ hasText: 'IT 取证工具' }).first()
  await expect(row).toBeVisible({ timeout: 20_000 })
  await row.getByRole('button', { name: /^检测 / }).click()
  await expect(page.locator('.ant-drawer-content')).toBeVisible({ timeout: 30_000 })
}

// ============================================================
// 一、非模态: 遮罩不许把左栏堵死
// ============================================================

test.describe('抽屉契约 · 非模态（浏览器级）', () => {
  test('⭐⭐⭐ 抽屉开着时左栏照样能点 —— 切模块的路没被遮罩堵死', async ({ page }) => {
    await openDetectionDrawer(page)

    // ⚠️ 若这里有全屏遮罩, 这次点击会被遮罩吃掉 ⇒ Playwright 会一直等
    //   (元素"可见"但点不到) ⇒ 用例超时 ⇒ 红。
    await page.getByTestId('module-switch-workforce').click({ timeout: 10_000 })
    await expect(page.getByTestId('rail-group-工位')).toBeVisible({ timeout: 10_000 })
  })

  test('⭐⭐ 页面上**没有**抽屉遮罩这一层', async ({ page }) => {
    await openDetectionDrawer(page)
    await expect(page.locator('.ant-drawer-content')).toBeVisible({ timeout: 30_000 })
    expect(
      await page.locator('.ant-drawer-mask').count(),
      '抽屉还带着全屏遮罩 ⇒ 左栏被挡住, 切模块的路被堵死',
    ).toBe(0)
  })
})

// ============================================================
// 二、响应式: 窄视口下抽屉不许被推出屏幕
// ============================================================

test.describe('抽屉契约 · 窄视口不出屏（浏览器级）', () => {
  test('⭐⭐⭐ 窄视口下抽屉完整落在视口内 (宽度不许写死 px)', async ({ page }) => {
    // ⚠️ 必须在**开抽屉之前**改视口 —— 抽屉宽度是相对视口算的。
    await page.setViewportSize({ width: 420, height: 780 })
    await openDetectionDrawer(page)

    const drawer = page.locator('.ant-drawer-content').first()
    await expect(drawer).toBeVisible({ timeout: 30_000 })

    // ⭐⭐⭐ 8-W 实测踩到: poll 的判据必须**能区分"滑入动画的中间帧"与"落位"**。
    //   抽屉从右边滑入 ⇒ 动画期间 x 从视口宽往 0 走
    //   ⇒ 「x >= 0」**一开始就成立** ⇒ 用它当判据 = 量到了中间帧
    //   ⇒ 量出来的右边缘还在视口外 ⇒ **假红**。
    //   ⇒ 判据改成**落位后才成立**的那一条: 右边缘回到视口内。
    const vp = page.viewportSize()!
    await expect
      .poll(
        async () => {
          const box = await drawer.boundingBox()
          return box ? box.x + box.width : Number.NaN
        },
        { timeout: 10_000 },
      )
      .toBeLessThanOrEqual(vp.width + 1)

    const box = await drawer.boundingBox()
    expect(box, '抽屉没有布局盒').toBeTruthy()
    expect(
      box!.x,
      `抽屉左边缘 ${box!.x}px 跑出视口 ⇒ 宽度写死了像素, 窄屏上整个抽屉被推出屏幕`,
    ).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width, '抽屉右边缘跑出视口').toBeLessThanOrEqual(vp.width + 1)
  })
})

// ============================================================
// 三、关闭是"关闭"不是"卸载" —— 退出动画的载体必须还在
// ============================================================

test.describe('抽屉契约 · 关闭要有退出动画（浏览器级）', () => {
  test('⭐⭐⭐ 点 X 之后抽屉是**滑出去**的, 不是瞬间消失', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('message-dock-fab').click()
    await expect(page.getByTestId('app-drawer-notification')).toBeVisible({ timeout: 10_000 })

    // ⭐⭐ 在**同一个页面上下文**里点关闭并立刻数抽屉:
    //   · 老实现 (关闭时 return null) ⇒ 抽屉被**卸载** ⇒ 此刻就是 0 个
    //   · 新实现 (open=false, 不卸载) ⇒ 抽屉还在滑出去 ⇒ 此刻仍有 1 个
    // 用同步的 evaluate 是为了**确定**: 不依赖任何等待时长。
    const stillMounted = await page.evaluate(() => {
      const closes = Array.from(document.querySelectorAll('.ant-drawer-close'))
      const btn = closes[closes.length - 1] as HTMLElement | undefined
      if (!btn) return -1
      btn.click()
      return document.querySelectorAll('.ant-drawer').length
    })

    expect(stillMounted, '没找到抽屉的关闭按钮').toBeGreaterThan(0)
    expect(
      stillMounted,
      '点关闭后抽屉**瞬间消失** ⇒ 退出动画被卸载吃掉了 (抽屉是"瞬间消失", 不是"滑出去")',
    ).toBeGreaterThan(0)

    // 之后它终究要消失 (不能变成"关不掉")
    await expect(page.locator('.ant-drawer')).toHaveCount(0, { timeout: 10_000 })
  })
})

// ============================================================
// 三之二、ESC 必须关得掉 —— 这是 8-W 自己引入的回归
// ============================================================

test.describe('抽屉契约 · ESC 关得掉（浏览器级）', () => {
  test('⭐⭐⭐ 焦点**不在抽屉里**时按 ESC ⇒ 抽屉也要关掉', async ({ page }) => {
    await openDetectionDrawer(page)
    const drawer = page.locator('.ant-drawer-content').first()
    await expect(drawer).toBeVisible({ timeout: 30_000 })

    // ⭐⭐⭐ 背景 (8-W 实测): 抽屉为了"不抢用户的位置"用了 `autoFocus={false}`,
    //   而 rc-drawer 的 ESC 处理挂在**面板**的 onKeyDown 上
    //   ⇒ 焦点不在面板里就收不到 ESC ⇒ **ESC 关不掉抽屉**。
    //   ⇒ 这里刻意**不点抽屉里的任何东西** (保持焦点在抽屉外),
    //   只按 ESC ⇒ 抽屉必须关掉。
    await page.keyboard.press('Escape')
    await expect(drawer, '按 ESC 之后抽屉还在 ⇒ ESC 关不掉抽屉 (8-W 的 autoFocus 回归)').toBeHidden(
      { timeout: 15_000 },
    )
  })
})

// ============================================================
// 四、换人显示的是那个人
// ============================================================

test.describe('抽屉契约 · 换人不能留旧数据（浏览器级）', () => {
  test('⭐⭐⭐ 抽屉开着时点**另一个**工位 ⇒ 抽屉里不能还是上一个人', async ({ page }) => {
    await openOffice(page)
    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first()).toBeVisible({ timeout: 30_000 })

    const count = await desks.count()
    test.skip(count < 2, '本环境只有一位在册员工 ⇒ 换人路径无法触发 (不是产品缺陷)')

    const first = await desks.nth(0).evaluate((el) => ({
      id: (el.getAttribute('data-testid') ?? '').replace('office-desk-', ''),
      name: (el.querySelector('.office-nameplate-name')?.textContent ?? '').trim(),
    }))
    const second = await desks.nth(1).evaluate((el) => ({
      id: (el.getAttribute('data-testid') ?? '').replace('office-desk-', ''),
      name: (el.querySelector('.office-nameplate-name')?.textContent ?? '').trim(),
    }))

    await desks.nth(0).click()
    const drawer = page.getByTestId('app-drawer-employee')
    await expect(drawer).toBeVisible({ timeout: 20_000 })
    await expect(drawer.getByTestId('employee-detail-name')).toHaveText(first.name, {
      timeout: 20_000,
    })

    // ⭐ 抽屉是**非模态**的 ⇒ 办公室画布仍可点 ⇒ 这条路径真实存在。
    await desks.nth(1).click()

    // 等抽屉内容换成第二个人
    // ⭐⭐⭐ 8-W 实测踩到: 否定断言必须**只盯这个人的名字**，
    //   不能扫**整个抽屉** —— 抽屉里还**合法地**出现着别的员工的名字
    //   (「可转交：IT 服务台 · HR 助理 · 财务专员 · …」那份名单)
    //   ⇒ 扫整个抽屉会把**名单里**的名字误判成"上一个人的数据还在"。
    // ⇒ 锚点 = `employee-detail-name`（本批给员工姓名加的稳定 testid）。
    const nameCell = drawer.getByTestId('employee-detail-name')
    await expect(nameCell).toHaveText(second.name, { timeout: 20_000 })
    // ⭐⭐ 关键: 上一个人的名字不许还挂着 (张冠李戴)
    await expect(nameCell).not.toHaveText(first.name, { timeout: 10_000 })
  })
})
