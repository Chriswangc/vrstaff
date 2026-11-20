/**
 * ============================================================
 * theme/cssVars.ts — 把"运行时才知道的值"送进样式层
 * ============================================================
 *
 * ⭐ 为什么需要它 (2026-11-20 批次 UX-v5 · PRD F-13-a「样式层收编」):
 *
 *   内联样式里混着两种东西:
 *     ① **声明** —— "这段字是什么色" "这个盒子有多宽"
 *        ⇒ 这一半**必须**住在 CSS 里(声明只有一个出处, 改一处生效);
 *     ② **值**   —— "此刻是成功还是失败" "进度是 62%"
 *        ⇒ 这一半只有运行时才知道, 只能由 JS 送进来。
 *
 *   ⇒ 做法: CSS 里写 `color: var(--fe-color)`, JS 只送 `--fe-color`。
 *     声明回到样式层, 内联里只剩一个变量赋值。
 *
 * ⭐ 为什么变量名统一带 `--fe-` 前缀:
 *   CSS 变量是**继承**的。若用短名 (--color), 祖先设过的同名变量
 *   会被子元素继承 ⇒ "这个字为什么是红的"变成查不清楚的事。
 *   ⇒ 统一前缀 = 统一语义 = 只有自己设的值会生效。
 *
 * ⭐ 为什么不是 `style={{ '--fe-color': v }}`:
 *   那是**对象字面量** —— PRD F-13-a 量的正是 `style={{` 的条数。
 *   这里返回的是一个变量, 组件里写 `style={cssVars({...})}` ⇒
 *   内联里不再有声明, 只有一次赋值。
 */

import type { CSSProperties } from 'react'

/**
 * 把一组"运行时才知道的值"交给样式层。
 *
 * @example
 * // CSS:  .fe-color { color: var(--fe-color); }
 * <span className="fe-color" style={cssVars({ '--fe-color': tone })}>状态</span>
 *
 * ⚠️ 值为 undefined 的键会被**丢掉** —— 语义是"这一项不设"，
 *   CSS 侧 `var(--fe-color)` 取不到值 ⇒ 该声明失效 ⇒ 元素继承父级的值。
 *   (这正是"可点时才染色"想要的: 不染色 ≠ 染成别的颜色。)
 */
export function cssVars(vars: Record<string, string | number | undefined>): CSSProperties {
  const out: Record<string, string | number> = {}
  for (const [k, v] of Object.entries(vars)) {
    if (v === undefined || v === null) continue
    out[k] = v
  }
  // React 的 CSSProperties 类型不含自定义属性 ⇒ 这里做一次窄化。
  return out as unknown as CSSProperties
}
