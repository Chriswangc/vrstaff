/**
 * ============================================================
 * uxv6Evidence.spec.ts — UX-v4 / UX-v5 的**逐屏截图证据**
 * ============================================================
 *
 * ⭐ 为什么需要截图证据:
 *   单测守"结构"(类名在不在、规则体有没有那条声明), 浏览器级断言守
 *   "几何"(左缘差 ≤ 1px、末行右缘 ≤ 16px) —— 但**看起来对不对**只有
 *   渲染出来看一眼才知道。本文件把 UX-v4 / UX-v5 的每一条落到具体屏,
 *   在两档视口下各拍一张, 作为交付证据。
 *
 * ⭐ 两档视口 (派单口径):
 *   1440×900 (常规桌面) 与 375×812 (窄屏, 375 是 iPhone 逻辑宽)。
 *   ⇒ 窄屏这一档是**必须**的: 左侧栏在 ≤768px 变成覆盖层, 宽屏下
 *     看不到的布局塌陷(左缘错位、表格单字独占一行)在窄屏才会现形。
 *
 * ⭐ 为什么要"额外档":
 *   有些条目**自带**视口口径 (UX-v4 P1-13 是 1280×800, UX-v5 P1-2 是
 *   1600×1000) ⇒ 那一档也拍, 否则证据拍的是别的尺寸, 不能证明那条。
 *
 * ⭐ 怎么跑:
 *   EVIDENCE_DIR=<输出目录> npx playwright test e2e/uxv6Evidence.spec.ts
 *   ⚠️ 不给 EVIDENCE_DIR 就**跳过** —— 否则每次跑常规浏览器级回归都会
 *   白拍一轮图 (而且 PNG 落盘不该由回归触发)。
 *
 * 命名: uxv4-<条目>-<屏>-<WxH>.png / uxv5-<条目>-<屏>-<WxH>.png
 *   (与 UX-v3 的 uxv3-*-<WxH>.png 同一套口径)
 */

import { test, expect, type Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

const OUT = process.env.EVIDENCE_DIR
const ENABLED = !!OUT
const OUT_DIR = OUT ? resolve(OUT) : ''

test.use({ storageState: AUTH_STATE_PATH })

/** 两档派单口径 + 各条目自带的视口。 */
const SIZES = [
  { w: 1440, h: 900, tag: '1440x900' },
  { w: 375, h: 812, tag: '375x812' },
]

/** 条目自带视口 (额外档)。 */
const EXTRA_SIZES: Record<string, { w: number; h: number; tag: string }> = {
  'uxv4-P1-13-rail-groups': { w: 1280, h: 800, tag: '1280x800' },
  'uxv5-P1-2-office-workspace': { w: 1600, h: 1000, tag: '1600x1000' },
}

/** 一条要拍的屏。 */
interface Shot {
  /** 文件名前缀 (不含尺寸后缀) */
  name: string
  /** 进入哪个视图 */
  view: string
  /** 额外动作 */
  prepare?: (page: Page) => Promise<void>
  /** 要拍全页吗 */
  fullPage?: boolean
}

const SHOTS: Shot[] = [
  // ─────────── UX-v4 (2026-11-19) ───────────
  {
    // F-05-b: 对话空态三块 (欢迎卡 / 推荐词组 / 输入区) 的左缘在同一条轴上
    name: 'uxv4-F-05-b-chat-empty',
    view: 'chat',
  },
  {
    // F-06-a: 文档抽屉 (560px) 里的表头不出现「单字独占一行」
    name: 'uxv4-F-06-a-docs-drawer',
    view: 'docs',
  },
  {
    // F-10-a: 主管页「团队」网格的末行右缘离容器右缘 ≤ --space-4
    name: 'uxv4-F-10-a-chief-team-grid',
    view: 'chief',
  },
  {
    // P1-13: 「会话」「文档」两个组标题同屏 (窄屏下左栏是覆盖层 ⇒ 要先唤出)
    name: 'uxv4-P1-13-rail-groups',
    view: 'chat',
    prepare: async (page) => {
      const vp = page.viewportSize()
      if (!vp || vp.width > 768) return
      const btn = page.getByTestId('topnav-menu')
      if (await btn.isVisible().catch(() => false)) {
        await btn.click()
        await page.getByTestId('module-rail').waitFor({ state: 'visible', timeout: 10_000 })
      }
    },
  },

  // ─────────── UX-v5 (2026-11-20) ───────────
  {
    // P1-2: 办公室 9 个工位一屏可见 (场景用 CSS 变量缩放, 不是 DOM 布局)
    name: 'uxv5-P1-2-office-workspace',
    view: 'office',
    fullPage: true,
  },
  {
    // P1-15: 两处空态形态一致 —— 同样的三块 + 同一条左缘轴 (对话侧)
    name: 'uxv5-P1-15-chat-empty',
    view: 'chat',
  },
  {
    // P1-15: 两处空态形态一致 —— 同样的三块 + 同一条左缘轴 (全部员工侧)
    name: 'uxv5-P1-15-employees-empty',
    view: 'employees',
  },
]

test.describe('2026-11-20 UX-v6 · D 组逐屏截图证据', () => {
  test.skip(!ENABLED, '需要显式指定 EVIDENCE_DIR (截图不该由常规回归触发)')

  test('⭐⭐ 逐屏截图 (两档视口 + 条目自带视口)', async ({ page }) => {
    mkdirSync(OUT_DIR, { recursive: true })
    const consoleErrors: string[] = []
    page.on('console', (m) => {
      if (m.type() === 'error') consoleErrors.push(m.text())
    })
    page.on('pageerror', (e) => consoleErrors.push(`[pageerror] ${e.message}`))

    const shots: string[] = []
    for (const shot of SHOTS) {
      const sizes = [...SIZES, ...(EXTRA_SIZES[shot.name] ? [EXTRA_SIZES[shot.name]] : [])]
      for (const size of sizes) {
        // ⭐⭐ 导航一律在**宽屏**做: 窄屏下左栏是覆盖层 (默认隐藏, 要点汉堡
        //   唤出), 走覆盖层导航会撞上"分组折叠 / 遮罩抢点击"这些与本用例无关的
        //   坑。窄屏那一档要验的是**布局**, 不是导航路径。
        //   ⇒ 先在 1440 宽导航到位, 再切到目标视口 (useNarrowViewport 监听
        //     resize ⇒ 窄屏形态会跟着切)。
        await page.setViewportSize({ width: 1440, height: 900 })
        await page.goto('/')
        await expect(page.getByTestId('module-rail')).toBeAttached({ timeout: 30_000 })
        await gotoView(page, shot.view)

        await page.setViewportSize({ width: size.w, height: size.h })
        await page.waitForTimeout(900)
        if (shot.prepare) await shot.prepare(page)
        // ⭐ 骨架屏消失才截图: 聚合接口实测 ~4.4s, 固定等待拍到的全是骨架
        await page
          .waitForSelector('.ant-skeleton', { state: 'detached', timeout: 15_000 })
          .catch(() => {})
        await page.waitForTimeout(1200)
        const file = resolve(OUT_DIR, `${shot.name}-${size.tag}.png`)
        await page.screenshot({ path: file, fullPage: !!shot.fullPage })
        shots.push(`${shot.name}-${size.tag}.png`)
        console.log(`OK   ${shot.name}-${size.tag}.png`)
      }
    }

    console.log(`\n共 ${shots.length} 张 ⇒ ${OUT_DIR}`)
    console.log(`console error: ${consoleErrors.length}`)
    for (const e of [...new Set(consoleErrors)].slice(0, 10)) console.log(`  ${e}`)
  })
})
