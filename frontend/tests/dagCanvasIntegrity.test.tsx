/**
 * dagCanvasIntegrity.test.tsx — DAG 画布的**渲染层**守卫 (批次 8-G)
 *
 * 守的性质 (与 dagCanvasGeometry.test.ts 的几何层互补 —— 一个管"算得对不对",
 * 一个管"画出来没有"):
 *
 *   1. ⭐ **每条边都画出来了** —— 旧实现里 `edgeLine()` 找不到节点就 `return null`,
 *      那条边**无声消失**: 不报错、不告警, 只有"元素个数对不上"这种
 *      **没人会去看**的迹象。现在每条边都有专属 testid ⇒ 可以指名道姓地问。
 *   2. ⭐ **主链边带流动动画类 + 强调色, 条件边不带** ——
 *      动效纪律("只有主链路边有极简流动动画")此前**只断言在数据层**
 *      (`DAG_EDGES.filter(e => e.main)`), 渲染层从没验过。
 *   3. ⭐ **图例样本与画布上的边同款** —— 图例改用真实的线样本,
 *      所以「图例说的」与「图上画的」在结构上不可能漂移; 这条守卫把它钉住。
 *   4. ⭐ **图例不再宣称「实线」** —— 旧图例写着「实线 = 主链路」,
 *      而实测 `stroke-dasharray` 只有 `6 5` 与 `3 4` 两种, **一条实线都没有**。
 */

import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'

import DagCanvas from '../src/components/pages/DagCanvas'
import { DAG_EDGES } from '../src/components/pages/dagTopology'
import { EDGE_STYLE } from '../src/components/pages/dagGeometry'

const MAIN_EDGE = DAG_EDGES.find((e) => e.main)!
const CONDITIONAL_EDGE = DAG_EDGES.find((e) => !e.main)!

describe('DagCanvas 渲染层 (批次 8-G)', () => {
  it('⭐ 每条边都画出来了, 一条都不许消失', () => {
    render(<DagCanvas />)

    const missing = DAG_EDGES.filter(
      (e) => !screen.queryByTestId(`dag-edge-${e.from}-${e.to}`),
    ).map((e) => `${e.from}→${e.to}`)

    expect(missing, '有条边在画布上消失了 (旧实现是静默 return null)').toEqual([])

    const rendered = document.querySelectorAll('path[data-testid^="dag-edge-"]')
    expect(rendered.length, '渲染出的边数与边表对不上').toBe(DAG_EDGES.length)

    // ⭐ 元素在 ≠ 画出来了: `d` 空的 path 是个**透明占位** ——
    //   元素计数对得上, 画布上却什么都没有。
    //   旧实现里 `edgeLine()` 返回 null 时正是这种形态(边消失)。
    const blank = DAG_EDGES.filter((e) => {
      const el = screen.queryByTestId(`dag-edge-${e.from}-${e.to}`)
      return !el || !(el.getAttribute('d') ?? '').trim()
    }).map((e) => `${e.from}→${e.to}`)

    expect(blank, '有条边是个空路径 ⇒ 它在画布上不存在').toEqual([])
  })

  it('⭐ 主链边带流动动画类与强调色, 条件边不带 (动效克制纪律)', () => {
    render(<DagCanvas />)

    const main = screen.getByTestId(`dag-edge-${MAIN_EDGE.from}-${MAIN_EDGE.to}`)
    const cond = screen.getByTestId(
      `dag-edge-${CONDITIONAL_EDGE.from}-${CONDITIONAL_EDGE.to}`,
    )

    expect(main.getAttribute('class')).toContain('dag-edge-flow')
    expect(cond.getAttribute('class') ?? '').not.toContain('dag-edge-flow')

    // ⭐ 主链与条件边必须**颜色不同** —— 8-G 之前的差别只有线宽 1.6 vs 1
    //   与虚线长短, 实测在缩放后几乎分辨不出。
    expect(main.getAttribute('stroke')).not.toBe(cond.getAttribute('stroke'))
  })

  it('⭐ 图例样本与画布上的边同款 (图例没有可能说谎)', () => {
    render(<DagCanvas />)

    const main = screen.getByTestId(`dag-edge-${MAIN_EDGE.from}-${MAIN_EDGE.to}`)
    const cond = screen.getByTestId(
      `dag-edge-${CONDITIONAL_EDGE.from}-${CONDITIONAL_EDGE.to}`,
    )
    const legendMain = screen.getByTestId('dag-legend-line-main')
    const legendCond = screen.getByTestId('dag-legend-line-conditional')

    expect(legendMain.getAttribute('stroke')).toBe(main.getAttribute('stroke'))
    expect(legendMain.getAttribute('stroke-width')).toBe(main.getAttribute('stroke-width'))
    expect(legendMain.getAttribute('stroke-dasharray')).toBe(
      main.getAttribute('stroke-dasharray'),
    )

    expect(legendCond.getAttribute('stroke')).toBe(cond.getAttribute('stroke'))
    expect(legendCond.getAttribute('stroke-width')).toBe(cond.getAttribute('stroke-width'))
    expect(legendCond.getAttribute('stroke-dasharray')).toBe(
      cond.getAttribute('stroke-dasharray'),
    )
  })

  it('⭐ 图例文案不再宣称「实线」(实测一条实线都没有)', () => {
    render(<DagCanvas />)

    const legend = screen.getByTestId('dag-legend')
    expect(legend.innerHTML).not.toContain('实线')
    // 图例必须给出两条边的名字 (靠样本自证, 不靠文字断言)
    expect(screen.getByTestId('dag-legend-label-main').textContent).toBe('主链路')
    expect(screen.getByTestId('dag-legend-label-conditional').textContent).toBe('条件边')
  })

  it('样式常量与渲染出来的属性一致 (一个真相源)', () => {
    render(<DagCanvas />)

    const main = screen.getByTestId(`dag-edge-${MAIN_EDGE.from}-${MAIN_EDGE.to}`)
    expect(main.getAttribute('stroke-width')).toBe(String(EDGE_STYLE.main.strokeWidth))
    expect(main.getAttribute('stroke-dasharray')).toBe(EDGE_STYLE.main.dasharray)
  })
})
