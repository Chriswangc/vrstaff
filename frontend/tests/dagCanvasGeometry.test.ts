/**
 * dagCanvasGeometry.test.ts — DAG 画布的**几何层**守卫 (批次 8-G)
 *
 * 守的性质:
 *   1. ⭐ **每条边都有几何** —— 旧实现里 `edgeLine()` 找不到节点就 `return null`,
 *      那条边**无声消失** (不报错、不告警、计数对不上也没人知道)。
 *      ⇒ 现在节点缺失必须表现为 `kind: 'unresolved'`, 而当前**一条都不许有**。
 *   2. ⭐ **没有任何一条线穿过与它无关的节点盒** ——
 *      这是 8-G 实测出来的真缺陷: 17 条回环边横穿整张画布, 造成 45 处穿越
 *      (被穿过的有 13 个节点, 包括 HITL 诊断门与合规闸)。
 *      ⇒ 视觉后果不是"线压字", 而是"线在无关节点处断开" ⇒ 读图的人会以为
 *      那条线连着那个节点 ⇒ **误读**。
 *   3. ⭐ **回环边确实走了绕行** —— 不能全走直线 (那是缺陷 2),
 *      也不能全绕 (那是把 45 处穿越换成 62 处折线噪音)。
 *   4. ⭐ **主链与条件边必须可区分** —— 图例靠它说话;
 *      旧实现的图例写着「实线 = 主链路」而图上一条实线都没有 (8-G 真缺陷 G-2)。
 *   5. **边 (from,to) 对必须唯一** —— 否则 testid 与 React key 会撞。
 */

import { describe, expect, it } from 'vitest'

import {
  EDGE_STYLE,
  computeEdgeGeometry,
  pathCrossings,
  type EdgeGeometry,
} from '../src/components/pages/dagGeometry'
import { DAG_EDGES, DAG_NODES } from '../src/components/pages/dagTopology'

const geometry: EdgeGeometry[] = computeEdgeGeometry(DAG_NODES, DAG_EDGES)

describe('DAG 连线几何 (批次 8-G)', () => {
  it('⭐ 每条边都有几何, 且没有一条是 unresolved (不许静默丢边)', () => {
    expect(geometry.length).toBe(DAG_EDGES.length)

    const unresolved = geometry.filter((g) => g.kind === 'unresolved')
    expect(
      unresolved.map((g) => `${g.from}→${g.to}`),
      '有边的端点节点不存在 ⇒ 这条边在画布上会消失',
    ).toEqual([])

    // 每条边都必须有可渲染的 path (空 path = 画不出来 = 消失)
    const empty = geometry.filter((g) => !g.path || g.points.length < 2)
    expect(empty.map((g) => `${g.from}→${g.to}`), '有边没有可渲染的路径').toEqual([])
  })

  it('⭐ 没有任何一条线穿过与它无关的节点盒', () => {
    const offenders = geometry
      .filter((g) => g.hits.length > 0)
      .map((g) => `${g.from}→${g.to} 穿过 ${g.hits.join(', ')}`)

    expect(
      offenders,
      '连线穿过了无关节点 ⇒ 视觉上那条线在那个节点处断开 ⇒ 读图的人会误以为它连着那个节点',
    ).toEqual([])
  })

  it('⭐ 绕行机制真的在工作: 有边被迫改道, 也有边保持直线', () => {
    const polylines = geometry.filter((g) => g.kind === 'routed')
    const lines = geometry.filter((g) => g.kind === 'straight')

    // ⭐ 存在折线 ⇒ 绕行机制在工作 (旧实现一条折线都没有)
    expect(polylines.length, '一条折线都没有 ⇒ 那 17 条横穿全图的线还在').toBeGreaterThan(0)
    // ⭐ 存在直线 ⇒ 没有过度绕 (否则画布变成一团折线)
    expect(lines.length, '所有边都折了 ⇒ 画布变成一团折线').toBeGreaterThan(0)

    // ⭐ 形状自洽: routed 必是折线, straight 必是两点
    const fakeRouted = polylines.filter((g) => g.points.length < 3)
    expect(fakeRouted.map((g) => `${g.from}→${g.to}`), '标成 routed 但仍是两点直线').toEqual([])

    const fakeStraight = lines.filter((g) => g.points.length !== 2)
    expect(fakeStraight.map((g) => `${g.from}→${g.to}`), '标成 straight 但不是两点直线').toEqual([])

    // ⭐ 确实有边是被迫改道的 (原「右缘→左缘」直线不可用)
    const detoured = geometry.filter((g) => g.detoured)
    expect(detoured.length, '没有任何边被迫改道 ⇒ 判据没在工作').toBeGreaterThan(0)
  })

  it('⭐ 主链与条件边在视觉上可区分 (图例的说法要有兑现)', () => {
    expect(EDGE_STYLE.main.strokeWidth).not.toBe(EDGE_STYLE.conditional.strokeWidth)
    expect(EDGE_STYLE.main.dasharray).not.toBe(EDGE_STYLE.conditional.dasharray)
    expect(EDGE_STYLE.main.animated).toBe(true)
    expect(EDGE_STYLE.conditional.animated).toBe(false)
  })

  it('边 (from,to) 对唯一 (testid 与 React key 不能撞)', () => {
    const seen = new Set<string>()
    const dupes: string[] = []
    for (const e of DAG_EDGES) {
      const key = `${e.from}→${e.to}`
      if (seen.has(key)) dupes.push(key)
      seen.add(key)
    }
    expect(dupes, '有重复的边 ⇒ testid 会撞, 守卫会指向错的元素').toEqual([])
  })

  it('碰撞判定本身是对的 (守卫失明 = 守卫假绿)', () => {
    const box = { id: 'n', box: { x: 100, y: 100, w: 100, h: 40 } }

    // 正穿盒子中间 ⇒ 命中
    expect(pathCrossings([{ x: 0, y: 120 }, { x: 300, y: 120 }], [box])).toEqual(['n'])
    // 完全在盒子下方 ⇒ 不命中
    expect(pathCrossings([{ x: 0, y: 200 }, { x: 300, y: 200 }], [box])).toEqual([])
    // 端点正好落在盒子左边界 (合法的出入形态) ⇒ 不命中
    expect(
      pathCrossings([{ x: 0, y: 120 }, { x: 100, y: 120 }], [box], ['n']),
    ).toEqual([])
    // ⭐ 但贴着**别人的**盒子边走 ⇒ 命中 (视觉上就是碰到了它)
    expect(
      pathCrossings([{ x: 0, y: 140 }, { x: 300, y: 140 }], [box], ['other']),
    ).toEqual(['n'])
  })
})
