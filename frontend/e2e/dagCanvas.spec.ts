/**
 * ============================================================
 * dagCanvas.spec.ts — 编排页 DAG 画布（浏览器级 · 批次 8-G）
 * ============================================================
 *
 * 为什么要有这一份:
 *   画布此前只有"渲染出来了"这一层验证（office.spec.ts）——
 *   **边连对了没有 / 动画真在跑没有 / 图例是不是在骗人**，一条都没验。
 *
 *   ⭐ 三条都是"效果层"性质，vitest 验不了（jsdom 没有真实 CSS 动画，
 *   也没有真实布局），只有真浏览器能验：
 *     ③ 主链边的流动动画**真在跑**（computed style）
 *     ④ 连线**不穿过无关节点盒**（真实 SVG 几何）
 *     ⑤ 图例与实现**一致**（图例样本 vs 画布上的边）
 *
 * ⚠️ 断言纪律:
 *   · 不写死节点名/边名/数量 —— 边用 `data-edge-from/to` 自述身份，
 *     数量与投影（dagTopology.ts）**交叉核对**，不写死"22 个"。
 *   · "动画在跑"钉的是**计算样式**，不是"class 在不在"——
 *     class 在但动画被 CSS 关掉，同样是缺陷。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { DAG_EDGES, DAG_NODES } from '../src/components/pages/dagTopology'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 120_000 })

async function openCanvas(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'orchestration')
  await expect(page.getByTestId('dag-canvas')).toBeVisible({ timeout: 30_000 })
  await page.waitForTimeout(500)
}

test.describe('编排页 DAG 画布（浏览器级）', () => {
  test('⭐ 画布渲染出的节点与边, 数量与投影一致 (渲染层不许丢)', async ({ page }) => {
    await openCanvas(page)

    const nodes = page.locator('[data-testid^="dag-node-"]')
    const edges = page.locator('path[data-testid^="dag-edge-"]')

    expect(await nodes.count(), '画布渲染出的节点数与投影对不上').toBe(DAG_NODES.length)
    expect(await edges.count(), '画布渲染出的边数与投影对不上').toBe(DAG_EDGES.length)

    // ⭐ 一条都不许是 unresolved (旧实现里 edgeLine() 返回 null ⇒ 边**无声消失**)
    const unresolved = page.locator('path[data-edge-kind="unresolved"]')
    expect(await unresolved.count(), '有边的端点节点不存在 ⇒ 那条边画不出来').toBe(0)
  })

  test('⭐ 主链边的流动动画真在跑 (钉计算样式, 不是钉 class)', async ({ page }) => {
    await openCanvas(page)

    const styles = await page.evaluate(() => {
      const paths = Array.from(
        document.querySelectorAll('path[data-testid^="dag-edge-"]'),
      ) as SVGPathElement[]
      const main = paths.filter((p) => (p.getAttribute('class') ?? '').includes('dag-edge-flow'))
      const cond = paths.filter((p) => !(p.getAttribute('class') ?? '').includes('dag-edge-flow'))
      const pick = (el: SVGPathElement | undefined) => {
        if (!el) return null
        const cs = getComputedStyle(el)
        return {
          animationName: cs.animationName,
          animationPlayState: cs.animationPlayState,
          animationDuration: cs.animationDuration,
          animationIterationCount: cs.animationIterationCount,
          stroke: el.getAttribute('stroke'),
        }
      }
      return {
        mainCount: main.length,
        condCount: cond.length,
        mainSample: pick(main[0]),
        condSample: pick(cond[0]),
      }
    })

    expect(styles.mainCount, '一条主链边都没有 (主链判据坏了)').toBeGreaterThan(0)
    expect(styles.condCount, '条件边全没了 (动效纪律坏了)').toBeGreaterThan(0)

    // ⭐ 动画**真的在跑**: 有名字 + 在运行 + 无限循环
    expect(styles.mainSample?.animationName, '主链边没有动画').toBe('dag-dash-march')
    expect(styles.mainSample?.animationPlayState, '主链边的动画没在跑').toBe('running')
    expect(styles.mainSample?.animationIterationCount).toBe('infinite')
    expect(styles.mainSample?.animationDuration).not.toBe('0s')

    // ⭐ 条件边必须**静止** (动效克制纪律)
    expect(styles.condSample?.animationName, '条件边不该有动画').toBe('none')

    // ⭐ 主链与条件边**颜色不同** —— 旧实现只差线宽, 缩放后根本分不出
    expect(styles.mainSample?.stroke).not.toBe(styles.condSample?.stroke)
  })

  test('⭐ 没有任何一条连线穿过与它无关的节点盒', async ({ page }) => {
    await openCanvas(page)

    const crossings = await page.evaluate(() => {
      // ⚠️ 必须用**专属** testid: 图例里的线样本也是 <svg>, 而它就画在
      //   dag-canvas 容器里 ⇒ 用 `dag-canvas svg` 会选中图例样本,
      //   节点盒列表为空 ⇒ **断言恒绿**(守卫失明)。
      const svg = document.querySelector('[data-testid="dag-topology-svg"]') as SVGSVGElement
      if (!svg) throw new Error('找不到拓扑 SVG (dag-topology-svg)')
      const groups = Array.from(svg.querySelectorAll('g[data-testid^="dag-node-"]'))
      const boxes: { id: string; x: number; y: number; w: number; h: number }[] = []
      for (const g of groups) {
        const id = (g.getAttribute('data-testid') ?? '').replace('dag-node-', '')
        const r = g.querySelector('rect') as SVGRectElement | null
        if (!r) continue
        boxes.push({
          id,
          x: Number(r.getAttribute('x')),
          y: Number(r.getAttribute('y')),
          w: Number(r.getAttribute('width')),
          h: Number(r.getAttribute('height')),
        })
      }

      // Liang-Barsky: 线段是否**进入**矩形。
      // ⚠️ 口径必须与前端几何模块一致 (dagGeometry.ts::pathCrossings):
      //   · 端点盒 (这条边自己的两端) 收缩 0.5px 容忍"出入"
      //   · 第三方盒用完整盒 —— 贴着别人的盒子边走 = 碰到了它
      function hits(
        x1: number, y1: number, x2: number, y2: number,
        bx: number, by: number, bw: number, bh: number,
        inset: number,
      ): boolean {
        const xmin = bx + inset, xmax = bx + bw - inset
        const ymin = by + inset, ymax = by + bh - inset
        if (xmax <= xmin || ymax <= ymin) return false
        const dx = x2 - x1, dy = y2 - y1
        let t0 = 0, t1 = 1
        const p = [-dx, dx, -dy, dy]
        const q = [x1 - xmin, xmax - x1, y1 - ymin, ymax - y1]
        for (let i = 0; i < 4; i++) {
          if (p[i] === 0) { if (q[i] < 0) return false; continue }
          const r = q[i] / p[i]
          if (p[i] < 0) { if (r > t1) return false; if (r > t0) t0 = r }
          else { if (r < t0) return false; if (r < t1) t1 = r }
        }
        return t1 >= t0
      }

      const out: string[] = []
      const paths = Array.from(
        document.querySelectorAll('path[data-testid^="dag-edge-"]'),
      ) as SVGPathElement[]
      for (const p of paths) {
        const from = p.getAttribute('data-edge-from') ?? ''
        const to = p.getAttribute('data-edge-to') ?? ''
        const d = p.getAttribute('d') ?? ''
        const nums = d.match(/-?\d+(?:\.\d+)?/g)?.map(Number) ?? []
        const pts: { x: number; y: number }[] = []
        for (let i = 0; i + 1 < nums.length; i += 2) pts.push({ x: nums[i], y: nums[i + 1] })
        for (const b of boxes) {
          if (b.id === from || b.id === to) continue
          const inset = 0
          for (let i = 0; i + 1 < pts.length; i++) {
            if (hits(pts[i].x, pts[i].y, pts[i + 1].x, pts[i + 1].y, b.x, b.y, b.w, b.h, inset)) {
              out.push(`${from}→${to} 穿过 ${b.id}`)
              break
            }
          }
        }
      }
      return out
    })

    expect(
      crossings,
      '连线穿过了与它无关的节点 ⇒ 视觉上那条线在那个节点处断开 ⇒ 读图的人会误以为它连着那个节点',
    ).toEqual([])
  })

  test('⭐ 图例与实现一致 (图例样本 vs 画布上的边)', async ({ page }) => {
    await openCanvas(page)

    const legend = await page.evaluate(() => {
      const paths = Array.from(
        document.querySelectorAll('path[data-testid^="dag-edge-"]'),
      ) as SVGPathElement[]
      const main = paths.find((p) => (p.getAttribute('class') ?? '').includes('dag-edge-flow'))
      const cond = paths.find((p) => !(p.getAttribute('class') ?? '').includes('dag-edge-flow'))
      const lm = document.querySelector('[data-testid="dag-legend-line-main"]') as SVGLineElement | null
      const lc = document.querySelector(
        '[data-testid="dag-legend-line-conditional"]',
      ) as SVGLineElement | null
      const legendText = document.querySelector('[data-testid="dag-legend"]')?.textContent ?? ''
      const attrs = (el: Element | null) =>
        el
          ? {
              stroke: el.getAttribute('stroke'),
              width: el.getAttribute('stroke-width'),
              dash: el.getAttribute('stroke-dasharray'),
            }
          : null
      return {
        main: attrs(main ?? null),
        cond: attrs(cond ?? null),
        legendMain: attrs(lm),
        legendCond: attrs(lc),
        legendText,
      }
    })

    expect(legend.main, '画布上找不到主链边').toBeTruthy()
    expect(legend.legendMain, '图例里没有主链线的样本').toBeTruthy()

    // ⭐ 图例样本与画布上的边**逐项相同**
    expect(legend.legendMain).toEqual(legend.main)
    expect(legend.legendCond).toEqual(legend.cond)

    // ⭐ 图例不许宣称「实线」—— 实测一条实线都没有 (8-G 真缺陷 G-2)
    expect(legend.legendText, '图例还在宣称「实线」').not.toContain('实线')
  })
})
