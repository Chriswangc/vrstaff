/**
 * ============================================================
 * useNarrowViewport.ts — 窄屏判定 (<768px)
 * ============================================================
 *
 * ⭐ 为什么要它 (2026-11-19 批次 UX-v2 · PRD F-03):
 *   375px 下左栏仍**常驻** 260px ⇒ 主画布只剩 115px (输入框只剩 67px),
 *   等于没有主画布。窄屏时左栏改成**覆盖层抽屉** (fixed) ⇒ 画布占满 100vw。
 *
 * ⭐ 为什么判定在 **JS** 里而不是纯 CSS:
 *   AntD 的 `<Sider width={...}>` 是 **props**, 读不到 CSS var
 *   (views.ts 顶部的注释已写明这条: 侧栏宽度是"两处真相")。
 *   纯 CSS 只能改**形态**, 改不了"这一版要不要占常驻宽度" ⇒
 *   断点必须在 JS 里判, CSS 只负责把 `.module-rail-overlay` 摆成 fixed。
 *
 * ⭐ 为什么不用 `matchMedia`:
 *   ① 单测环境 (tests/setup.ts) 把 `matchMedia` 打桩成"永不匹配" ——
 *      用它做主判据会让 jsdom 下的行为**依赖桩**, 而不是依赖真实宽度;
 *   ② `innerWidth` + resize 事件覆盖了同一批场景, 且没有兼容分支。
 *   ⇒ 判据 = `window.innerWidth <= 768` (与 PRD F-03-a 的验收口径同档)。
 */

import { useEffect, useState } from 'react'

/** 窄屏断点 (px)。≤ 该值 = 窄屏形态 (左栏覆盖层)。 */
export const NARROW_BREAKPOINT = 768

function isNarrow(): boolean {
  if (typeof window === 'undefined') return false
  return window.innerWidth <= NARROW_BREAKPOINT
}

/**
 * 当前是否处于窄屏 (<768px)。
 *
 * ⚠️ 首帧就是按真实宽度算的 ⇒ 首屏**不会**先画成宽屏再跳成窄屏。
 */
export function useNarrowViewport(): boolean {
  const [narrow, setNarrow] = useState<boolean>(isNarrow)

  useEffect(() => {
    const onResize = () => setNarrow(isNarrow())
    window.addEventListener('resize', onResize)
    // 挂载时再量一次: 首帧到 effect 之间可能已经改过宽度
    onResize()
    return () => window.removeEventListener('resize', onResize)
  }, [])

  return narrow
}
