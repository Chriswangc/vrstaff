/**
 * ============================================================
 * officeFit.test.ts — 办公室「适应一屏」的缩放计算守卫
 * ============================================================
 *
 * ⭐ 为什么要有这条 (2026-11-21 欠账修复):
 *   缩放系数算错 ⇒ 9 个工位装不进一屏 (页面多出一截滚动条) ——
 *   而这件事**只有真浏览器里看得见** (jsdom 没有布局引擎)。
 *   ⇒ 把这段数学抽成纯函数 (components/officeFit.ts), 在这里用
 *     **真实量到的尺寸**把它的三条不变式钉死。
 *
 * ⭐ 样本来自 2026-11-21 的浏览器级实测 (e2e/uxv5Layout.spec.ts P1-2):
 *   视口 1600×1000 ⇒ 页面 clientHeight 952
 *   (32px×2 内边距 ⇒ 内容盒 888) + 页头与公告板占掉 136px
 *   + 场景自己的 margin-bottom 24px + 房间自然高度 1144px。
 *   ⇒ 旧算法 (按 offsetHeight 求和, 看不见 margin) 缩放后仍溢出 56px。
 */

import { describe, it, expect } from 'vitest'
import { computeOfficeFit, DEFAULT_FIT_SLACK } from '../src/components/officeFit'

/** 实测样本 (浏览器级, 2026-11-21)。 */
const REAL = {
  roomHeight: 1144,
  roomWidth: 1340,
  contentHeight: 888,
  contentWidth: 1340,
  sceneTop: 136,
  sceneMarginBottom: 24,
}

describe('⭐⭐⭐ 办公室「适应一屏」的缩放计算', () => {
  it('⭐⭐⭐ 实测样本 ⇒ 系数 < 1 且占位高度为正 (缩放真的被算出来了)', () => {
    const fit = computeOfficeFit(REAL)
    expect(fit, '算不出缩放系数 ⇒ 一屏可见这条永远兑现不了').toBeTruthy()
    expect(fit!.scale).toBeGreaterThan(0)
    expect(fit!.scale).toBeLessThan(1)
    expect(fit!.height).toBeGreaterThan(0)
  })

  it('⭐⭐⭐ 不变式 ①: 只缩不放 (放大到 1 以上场景会失真)', () => {
    for (const room of [REAL, { ...REAL, roomHeight: 10, roomWidth: 10 }]) {
      const fit = computeOfficeFit(room)
      if (fit) expect(fit.scale).toBeLessThanOrEqual(1)
    }
    // 房间比可用空间小 ⇒ 不缩 (scale = 1), 但占位高度仍然是房间的自然高度
    const small = computeOfficeFit({ ...REAL, roomHeight: 200, roomWidth: 200 })
    expect(small!.scale).toBe(1)
    expect(small!.height).toBe(200)
  })

  it('⭐⭐⭐ 不变式 ②: 场景上缘 + 占位高度 + 场景下边距 ≤ 内容盒高度 (页面不滚动)', () => {
    const fit = computeOfficeFit(REAL)!
    const total = REAL.sceneTop + fit.height + REAL.sceneMarginBottom
    expect(
      total,
      `场景上缘 ${REAL.sceneTop} + 占位 ${fit.height} + 下边距 ${REAL.sceneMarginBottom} `
        + `= ${total} > 内容盒 ${REAL.contentHeight} ⇒ 页面会多出一截滚动条`,
    ).toBeLessThanOrEqual(REAL.contentHeight)
  })

  it('⭐⭐⭐ 不变式 ③: 占位高度 ≥ 画出来的高度 (房间不会被自己的占位裁掉)', () => {
    const fit = computeOfficeFit(REAL)!
    expect(
      fit.height,
      `占位 ${fit.height} < 房间画出来的高度 ${(REAL.roomHeight * fit.scale).toFixed(2)} `
        + '⇒ 缩放后的房间会被占位盒裁掉一截',
    ).toBeGreaterThanOrEqual(REAL.roomHeight * fit.scale)
  })

  it('⭐⭐ 回归: 旧算法漏掉场景下边距 ⇒ 装不下 ⇒ 本守卫能抓到', () => {
    // 旧算法 (2026-11-21 之前的 computeFit): 可用高度 = 内容盒 - 场景上缘
    // ⇒ 场景自己的 margin-bottom (24px) 被漏掉 ⇒ 缩放后页面仍溢出。
    const oldWay = computeOfficeFit({ ...REAL, sceneMarginBottom: 0 })!
    // ⚠️ 页面真实高度里**含**那段 margin —— 漏算它就等于把它白送出去
    const oldTotal = REAL.sceneTop + oldWay.height + REAL.sceneMarginBottom
    expect(
      oldTotal,
      '漏掉场景下边距后居然也装得下 ⇒ 说明不变式 ② 的判据失效了',
    ).toBeGreaterThan(REAL.contentHeight)
  })

  it('⭐⭐ 余量 ≥ 1 是硬要求 (占位高度向上取整, 余量 0 会差 1px)', () => {
    const noSlack = computeOfficeFit({ ...REAL, slack: 0 })!
    const total = REAL.sceneTop + noSlack.height + REAL.sceneMarginBottom
    // 余量 0 ⇒ 最多差 1px (ceil 的代价); 余量 ≥ 1 ⇒ 一像素不差
    expect(total - REAL.contentHeight).toBeLessThanOrEqual(1)
    expect(DEFAULT_FIT_SLACK).toBeGreaterThanOrEqual(1)
    const withSlack = computeOfficeFit({ ...REAL, slack: DEFAULT_FIT_SLACK })!
    expect(REAL.sceneTop + withSlack.height + REAL.sceneMarginBottom).toBeLessThanOrEqual(
      REAL.contentHeight,
    )
  })

  it('⭐⭐ 量不到 ⇒ 不给数 (首帧 / 宽度为 0 ⇒ 保持现状, 不写 0 进去)', () => {
    expect(computeOfficeFit({ ...REAL, roomHeight: 0 })).toBeNull()
    expect(computeOfficeFit({ ...REAL, roomWidth: 0 })).toBeNull()
    expect(computeOfficeFit({ ...REAL, contentHeight: 0 })).toBeNull()
    expect(computeOfficeFit({ ...REAL, contentWidth: 0 })).toBeNull()
    expect(computeOfficeFit({ ...REAL, roomHeight: Number.NaN })).toBeNull()
  })

  it('⭐⭐ 这一屏根本放不下 ⇒ 不缩 (缩了也装不下, 硬缩只会看不清)', () => {
    // 场景上缘已经吃掉了大半屏 ⇒ 可用高度不足 ⇒ 交回 null
    expect(computeOfficeFit({ ...REAL, sceneTop: 800 })).toBeNull()
    expect(computeOfficeFit({ ...REAL, contentWidth: 100 })).toBeNull()
  })
})
