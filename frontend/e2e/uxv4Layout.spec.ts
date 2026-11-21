/**
 * ============================================================
 * uxv4Layout.spec.ts — 2026-11-19 UX-v4 的**浏览器级**布局断言
 * ============================================================
 *
 * ⭐ 为什么单测守不了这些:
 *   jsdom 没有布局引擎 ⇒ 算不出 boundingBox / 渲染宽度 / 表头行高。
 *   ⇒ 这些性质必须**在真浏览器里**量 (本文件),
 *     单测只守**结构** (见 frontend/tests/uxv4PrdItems.test.ts)。
 *
 * ⭐ 守的四条:
 *   F-05-b  对话空态三块 (欢迎卡 / 推荐词组 / 输入区) 的左缘在同一条轴上
 *           (boundingBox.x 差值 ≤ 1px);
 *   F-06-a  文档抽屉 (560px) 里的表头**不出现「单字独占一行」**;
 *   F-10-a  主管页「团队」网格的**末行右缘**离容器右缘 ≤ 一个 --space-4;
 *   P1-13   1280×800 下「会话」「文档」两个**组标题同屏**。
 *
 * ⚠️ 读一次就会失真的地方一律用 `expect.poll` (仓库纪律: e2eRaceHygiene);
 *   值从 poll 回调里带出来, 不在回调外二次读。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

/** 打开应用并进到知识库模块 (对话是它的默认画布)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoView(page, 'chat')
}

test.describe('2026-11-19 UX-v4 · 布局断言', () => {
  test('⭐⭐⭐ F-05-b: 对话空态三块的左缘在同一条轴上 (差值 ≤ 1px)', async ({ page }) => {
    await openKnowledge(page)

    // ⚠️ 空态要**没有会话**才会渲染欢迎卡; 若已有会话则断言不了三块。
    //    ⇒ 这里用「欢迎卡在不在」来决定: 不在就**真的 skip** 并写明原因,
    //      而不是"悄悄通过"(悄悄通过 = 这条守卫永远绿 = 判据失明)。
    const welcome = page.getByTestId('chat-empty-welcome')
    const hasEmpty = await welcome.isVisible().catch(() => false)
    test.skip(!hasEmpty, '当前账号已有会话 ⇒ 空态三块不存在, 本条不适用')
    if (!hasEmpty) return

    let xs: number[] | null = null
    await expect
      .poll(
        async () => {
          const boxes = await Promise.all([
            welcome.boundingBox(),
            page.getByTestId('chat-empty-suggestions').boundingBox(),
            page.getByTestId('chat-empty-input').boundingBox(),
          ])
          if (boxes.some((b) => b === null)) return false
          xs = boxes.map((b) => Math.round(b!.x))
          return true
        },
        { timeout: 20_000, message: '取不到空态三块的 boundingBox' },
      )
      .toBe(true)

    const [x1, x2, x3] = xs!
    expect(
      Math.max(x1, x2, x3) - Math.min(x1, x2, x3),
      `三块左缘不在同一条轴上: 欢迎卡 x=${x1} / 推荐词 x=${x2} / 输入区 x=${x3}`,
    ).toBeLessThanOrEqual(1)
  })

  test('⭐⭐⭐ F-06-a: 文档抽屉 (560px) 的表头不出现「单字独占一行」', async ({ page }) => {
    await openKnowledge(page)
    await gotoView(page, 'docs')

    const drawer = page.getByTestId('app-drawer-document')
    await expect(drawer).toBeVisible({ timeout: 30_000 })

    // ⭐ ① 表头行高 ≤ 32px (PRD F-06-c) —— 表头不得被压成三行单字
    let headerHeight = 0
    await expect
      .poll(
        async () => {
          const th = drawer.locator('.ant-table-thead th').first()
          if ((await th.count()) === 0) return false
          const box = await th.boundingBox()
          if (!box) return false
          headerHeight = Math.round(box.height)
          return true
        },
        { timeout: 20_000, message: '取不到文档表格的表头' },
      )
      .toBe(true)

    expect(
      headerHeight,
      `表头行高 ${headerHeight}px ⇒ 表头被压成了多行(「文/件/名」那种)`,
    ).toBeLessThanOrEqual(32)

    // ⭐ ② 每列表头都不得「单字独占一行」: 表头占用的高度 ≤ 一个行高
    let lineCounts: number[] = []
    await expect
      .poll(
        async () => {
          const ths = drawer.locator('.ant-table-thead th')
          const n = await ths.count()
          if (n === 0) return false
          const out: number[] = []
          for (let i = 0; i < n; i++) {
            const th = ths.nth(i)
            const ratio = await th.evaluate((el) => {
              const cs = window.getComputedStyle(el)
              const lh = parseFloat(cs.lineHeight)
              const lineHeight = Number.isFinite(lh) && lh > 0 ? lh : parseFloat(cs.fontSize) * 1.5
              return Math.round(el.scrollHeight / lineHeight)
            })
            out.push(ratio)
          }
          lineCounts = out
          return true
        },
        { timeout: 20_000, message: '取不到文档表格的表头行数' },
      )
      .toBe(true)

    for (const [i, lines] of lineCounts.entries()) {
      expect(
        lines,
        `第 ${i + 1} 列表头占了 ${lines} 行 ⇒ 出现「单字独占一行」的折行`,
      ).toBeLessThanOrEqual(1)
    }
  })

  test('⭐⭐⭐ F-10-a: 主管页「团队」网格的末行右缘离容器右缘 ≤ 16px', async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 })
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await gotoView(page, 'chief')

    const team = page.getByTestId('chief-team-section')
    await expect(team).toBeVisible({ timeout: 30_000 })

    let gap = -1
    await expect
      .poll(
        async () => {
          const grid = team.locator('.employees-chief-grid-row')
          if ((await grid.count()) === 0) return false
          const items = grid.locator('.employees-card-cell')
          const n = await items.count()
          if (n === 0) return false
          const boxes: { x: number; y: number; w: number }[] = []
          for (let i = 0; i < n; i++) {
            const b = await items.nth(i).boundingBox()
            if (!b) return false
            boxes.push({ x: b.x, y: b.y, w: b.width })
          }
          const maxY = Math.max(...boxes.map((b) => b.y))
          const lastRow = boxes.filter((b) => Math.abs(b.y - maxY) < 4)
          const rowRight = Math.max(...lastRow.map((b) => b.x + b.w))
          const gridBox = await grid.boundingBox()
          if (!gridBox) return false
          gap = Math.round(gridBox.x + gridBox.width - rowRight)
          return true
        },
        { timeout: 20_000, message: '取不到主管页团队网格的末行右缘' },
      )
      .toBe(true)

    expect(gap, `末行右缘离容器右缘 ${gap}px ⇒ 末行留了半行空缺`).toBeLessThanOrEqual(16)
  })

  test('⭐⭐ P1-13: 1280×800 下「会话」「文档」两个组标题同屏', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })

    const convTitle = page.getByTestId('rail-group-title-会话')
    const docTitle = page.getByTestId('rail-group-title-文档')
    await expect(convTitle).toBeVisible({ timeout: 30_000 })

    let boxes: { conv: { y: number }; doc: { y: number } } | null = null
    await expect
      .poll(
        async () => {
          const a = await convTitle.boundingBox()
          const b = await docTitle.boundingBox()
          if (!a || !b) return false
          boxes = { conv: a, doc: b }
          return true
        },
        { timeout: 20_000, message: '取不到「会话」「文档」两个组标题的位置' },
      )
      .toBe(true)

    const { conv, doc } = boxes!
    expect(
      doc.y,
      `「文档」组标题在 y=${doc.y}, 视口高 800 ⇒ 被会话列表顶出屏了`,
    ).toBeLessThan(800)
    expect(doc.y, '「文档」组标题应当在「会话」组标题下方').toBeGreaterThan(conv.y)
  })
})
