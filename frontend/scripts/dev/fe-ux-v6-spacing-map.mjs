/**
 * fe-ux-v6-spacing-map.mjs — 间距归位的**唯一映射出处**
 *
 * ⭐⭐ 为什么单独抽一个文件:
 *   之前"归位脚本"与"归位表生成脚本"各写了一份"最近刻度"的算法,
 *   改了规则只改一处 ⇒ 表和实际落地对不上 (2026-11-21 实测踩到:
 *   表上写着 6px→4px, 实际落地是 6px→8px)。
 *   ⇒ 现在**两个脚本都从这里 import**, 规则只有一份。
 */

/** 刻度: tokens.css 的 --space-* 一族 (加 0)。 */
export const SPACE_TOKENS = [
  ['--space-1', 4],
  ['--space-2', 8],
  ['--space-3', 12],
  ['--space-4', 16],
  ['--space-5', 20],
  ['--space-6', 24],
  ['--space-8', 32],
  ['--space-10', 40],
  ['--space-12', 48],
]

/** 刻度值集合 (含 0) —— 守卫与扫描脚本用它判"是不是刻度值"。 */
export const SCALE = new Set([0, ...SPACE_TOKENS.map(([, v]) => v)])

/** 例外: 这些值不动 (逐条理由写进交付报告 + 守卫的 EXCEPTIONS)。 */
export const EXCEPTED_VALUES = new Set(['1px', '-1px', '-2.5px', '1.2em'])

/**
 * 盒子间距属性 (kebab-case)。
 *
 * ⚠️⚠️ 必须用 CSS 的 **kebab-case** 写法:
 *   写成 camelCase (marginBottom) 时 `margin-bottom: 6px` **匹配不上**
 *   ⇒ 那些声明整条漏过去 (2026-11-21 实测: 首轮 79 处里有一半没被扫到)。
 */
export const SPACING_PROPS = new Set([
  'margin', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
  'margin-block', 'margin-block-start', 'margin-block-end', 'margin-inline', 'margin-inline-start', 'margin-inline-end',
  'padding', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left',
  'padding-block', 'padding-block-start', 'padding-block-end', 'padding-inline', 'padding-inline-start', 'padding-inline-end',
  'gap', 'row-gap', 'column-gap',
])

/**
 * 一个 px 值归位成刻度 token。
 *
 * ⚠️ **已经落在刻度上的值一律不动** (8px / 12px / 20px …):
 *   评审的规矩是"间距属性只许落刻度值或 0" ⇒ 刻度值本身**合规**,
 *   把它们也改成 var() 只是无谓的 diff (全样式层 267 处)。
 *
 * ⚭� 等距时取**更宽**的一侧 (2026-11-21 评审 22:55 的列举顺序):
 *   评审给的映射是 "10px → --space-3(12px) 或 --space-2(8px)"、
 *   "6px → 4 或 8"、"2px → 4"、"22px → --space-6(24px)" ——
 *   其中 2px 与 22px 只给了一档 ⇒ 按"更宽"取正好对上;
 *   两处给了两档的按**列举的第一档**取 (10px→12px / 6px→8px)。
 *
 * @returns [token, value] 或 null (已经在刻度上 / 无需改)
 */
export function toToken(px) {
  let best = null
  let bestDist = Infinity
  // 0 也是刻度上的一档 (清掉留白) ⇒ 参与"最近"比较; 等距时取**更宽**的一侧。
  const cands = [[null, 0], ...SPACE_TOKENS]
  for (const [token, value] of cands) {
    if (value === px) return null          // 已在刻度上 ⇒ 不动
    const d = Math.abs(value - px)
    // 等距时取更大的那档: 用 <= 覆盖 ⇒ 后来的更大值会替换先前的小值
    if (d <= bestDist) { bestDist = d; best = [token, value] }
  }
  return best
}

/** 一个值是不是"例外" (不动)。 */
export function isExcepted(token) {
  return EXCEPTED_VALUES.has(token)
}
