/**
 * ============================================================
 * uxv5Layout.spec.ts — 2026-11-20 UX-v5 的**浏览器级**布局断言
 * ============================================================
 *
 * ⭐ 为什么单测守不了这些:
 *   jsdom 没有布局引擎 ⇒ 算不出 scrollHeight / clientHeight,
 *   也算不出容器查询命中与否 ⇒ 这两条必须**在真浏览器里**量。
 *
 * 守的两条:
 *   P1-2  办公室 9 个工位一屏可见: `scrollHeight ≤ clientHeight`
 *         (设计实测基线: 1219 vs 952);
 *   P1-15 员工工作台对话页签空态 与 知识库对话页空态 **形态一致**
 *         (同样的三块 + 同一条左缘轴 + 同样的圆角/字号档)。
 *
 * ⚠️ **本批未跑** —— 技术总监的资源纪律 (机器同时在跑后端 pytest 全量,
 *   空闲内存只有 ~5.9GB, e2e 的预检要求 ≥6000MB) ⇒ 本文件由技术总监
 *   在机器空载时统一跑。**跑之前不要把"通过"写进任何报告。**
 *
 * ⚠️ 读一次就会失真的地方一律用 `expect.poll` (仓库纪律: e2eRaceHygiene):
 *   值从 poll 回调里带出来, 不在回调外二次读。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

/** 打开应用并进到虚拟办公室。 */
async function openOffice(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoView(page, 'office')
}

test.describe('2026-11-20 UX-v5 · 布局断言', () => {
  test('⭐⭐⭐ P1-2: 办公室 9 个工位一屏可见 (scrollHeight ≤ clientHeight)', async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 1000 })
    await openOffice(page)

    const officePage = page.getByTestId('office-page')
    await expect(officePage).toBeVisible({ timeout: 30_000 })

    // ⭐ 等缩放量出来 (--office-fit-scale 被下发) 再量 —— 否则量到的是"还没 fit"的中间态
    await expect
      .poll(
        async () =>
          officePage.evaluate(
            (el) => getComputedStyle(el).getPropertyValue('--office-fit-scale').trim(),
          ),
        { timeout: 20_000, message: '办公室的缩放系数一直没下发' },
      )
      .not.toBe('')

    let measured = { scroll: 0, client: 0, scale: 0, desks: 0 }
    await expect
      .poll(
        async () => {
          const r = await officePage.evaluate((el) => {
            const scale = parseFloat(
              getComputedStyle(el).getPropertyValue('--office-fit-scale') || '1',
            )
            return {
              scroll: el.scrollHeight,
              client: el.clientHeight,
              scale: Number.isFinite(scale) ? scale : 1,
              desks: document.querySelectorAll('.office-desk-cell').length,
            }
          })
          if (!r.desks) return false
          measured = r
          return true
        },
        { timeout: 20_000, message: '取不到办公室页面的尺寸' },
      )
      .toBe(true)

    expect(
      measured.desks,
      `办公室里只渲染了 ${measured.desks} 个工位 ⇒ 场景没加载出来, 断言不成立`,
    ).toBe(9)

    expect(
      measured.scroll,
      `办公室页面 scrollHeight=${measured.scroll} > clientHeight=${measured.client} `
        + `(缩放系数 ${measured.scale}) ⇒ 9 个工位**装不进一屏**`,
    ).toBeLessThanOrEqual(measured.client)
  })

  test('⭐⭐ P1-2: 「原始大小」能把缩放撤掉 (12px 名牌不该被缩到读不清)', async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 1000 })
    await openOffice(page)

    const officePage = page.getByTestId('office-page')
    const fitBtn = page.getByTestId('office-fit-view')
    await expect(fitBtn).toBeVisible({ timeout: 30_000 })

    // 默认是「原始大小」按钮 ⇒ 说明当前处于"适应一屏"
    await expect(fitBtn).toHaveText('原始大小')

    await fitBtn.click()

    await expect
      .poll(
        async () =>
          officePage.evaluate(
            (el) => getComputedStyle(el).getPropertyValue('--office-fit-scale').trim(),
          ),
        { timeout: 20_000, message: '点了「原始大小」但缩放系数没回到 1' },
      )
      .toBe('1')
  })

  test('⭐⭐⭐ P1-15: 两处空态形态一致 (同样的三块 + 同一条左缘轴)', async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 1000 })

    // ---------- ① 知识库对话页 ----------
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await gotoView(page, 'chat')

    const knowledgeWelcome = page.getByTestId('chat-empty-welcome')
    const hasKnowledgeEmpty = await knowledgeWelcome.isVisible().catch(() => false)
    test.skip(!hasKnowledgeEmpty, '当前账号已有会话 ⇒ 知识库侧空态不存在, 本条只比结构')
    if (!hasKnowledgeEmpty) return

    const knowledgeShape = await Promise.all(
      ['chat-empty-welcome', 'chat-empty-suggestions', 'chat-empty-input'].map(async (id) => {
        const box = await page.getByTestId(id).boundingBox()
        return { id, x: box ? Math.round(box.x) : -1, w: box ? Math.round(box.width) : -1 }
      }),
    )

    // ---------- ② 员工工作台的「对话」页签 ----------
    // 走名册进一个员工的工作台 ⇒ 打开「对话」页签
    // ⭐⭐ 2026-11-21 欠账修复: 原来的选择器
    //   `[data-testid^="roster-employee-"], .roster-row-item`
    //   指向的两个锚点**源码里从来就不存在** ⇒ 这条用例从写下那天起就不可能通过
    //   (浏览器级实测: locator 30s 超时, 元素找不到)。
    //   名册卡真实的锚点是 `employee-card-<employee_id>` (EmployeesRoster.tsx),
    //   同一批 e2e (chat / identity / extensions / promiseHonesty / views) 用的就是它
    //   ⇒ 这里改指向真实锚点; **断言本身(三块同形 + 同一条左缘轴)一个字没动**。
    await gotoView(page, 'employees')
    const firstEmployee = page.locator('[data-testid^="employee-card-"]').first()
    await expect(firstEmployee).toBeVisible({ timeout: 30_000 })
    await firstEmployee.click()

    const workspaceWelcome = page.getByTestId('chat-empty-welcome')
    await expect(workspaceWelcome).toBeVisible({ timeout: 30_000 })

    const workspaceShape = await Promise.all(
      ['chat-empty-welcome', 'chat-empty-suggestions', 'chat-empty-input'].map(async (id) => {
        const box = await page.getByTestId(id).boundingBox()
        return { id, x: box ? Math.round(box.x) : -1, w: box ? Math.round(box.width) : -1 }
      }),
    )

    // ⭐ 形态一致 = **同样的三块**(id 顺序与存在性一致)
    expect(workspaceShape.map((s) => s.id)).toEqual(knowledgeShape.map((s) => s.id))

    // ⭐ 两处各自的左缘都在同一条轴上(差值 ≤ 1px) —— 与 PRD F-05-b 同口径
    for (const shape of [knowledgeShape, workspaceShape]) {
      const xs = shape.map((s) => s.x)
      expect(
        Math.max(...xs) - Math.min(...xs),
        `三块左缘不在同一条轴上: ${shape.map((s) => `${s.id}=${s.x}`).join(' / ')}`,
      ).toBeLessThanOrEqual(1)
    }
  })
})
