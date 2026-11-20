#!/usr/bin/env node
/**
 * fe-ux-v6-patch-spacing.mjs — 样式层间距属性**归位到刻度** (UX-v6 评审驳回项)
 *
 * ⭐ 为什么要有这一步 (技术总监 2026-11-21 驳回):
 *   "你把 2px/5px/22px/72px 这类值原样搬进样式层 = 把纪律违例**换个地方
 *   存起来** —— uxv6StyleLiteralGuard 只查行高/时长/字号, 不查间距 ⇒ 这些值
 *   搬进去之后没有任何东西会拦它们, 而且下次有人改刻度会漏改一半。"
 *   ⇒ 间距属性只许落刻度值或 0; 尺寸属性保留 px; 真正不能动的**逐条登记**。
 *
 * ── 归位规则 ────────────────────────────────────────────────────────────
 *   刻度: 0 / 4 / 8 / 12 / 16 / 24 / 32 / 48 (px)
 *   取**最近**的刻度值; 等距时取**更紧**的一侧 ——
 *   收紧不会把版面挤破 (不会换行/溢出), 放宽可能让窄容器换行。
 *   例: 6px → 4px (6 到 4 和 8 都是 2, 取紧) · 22px → 24px (2 比 6 近)。
 *
 * ── 例外 (登记在交付报告, 不静默留) ────────────────────────────────────
 *   1px: 发丝线 / 像素级微调 (负边距的视觉隐藏、芯片的 1px 垂直内边距)
 *        ⇒ 动它会改形状, 不是"间距"。
 *
 * 用法: node scripts/dev/fe-ux-v6-patch-spacing.mjs <frontend-root> [--write]
 */
import { readFileSync, writeFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2]
const WRITE = process.argv.includes('--write')
const STYLES = join(FRONTEND, 'src', 'styles')

/** 刻度。 */
const SCALE = [0, 4, 8, 12, 16, 24, 32, 48]
/** 例外值 (不动)。 */
const KEEP = new Set(['1px', '-1px'])

/** 间距属性 (盒子间距; 不含 top/right/bottom/left/inset —— 那是定位偏移)。 */
const SPACING_PROPS = new Set([
  'margin', 'marginTop', 'marginRight', 'marginBottom', 'marginLeft',
  'marginBlock', 'marginBlockStart', 'marginBlockEnd', 'marginInline', 'marginInlineStart', 'marginInlineEnd',
  'padding', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
  'paddingBlock', 'paddingBlockStart', 'paddingBlockEnd', 'paddingInline', 'paddingInlineStart', 'paddingInlineEnd',
  'gap', 'rowGap', 'columnGap',
])

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

/** 最近的刻度值 (等距取更紧的一侧)。 */
function toScale(px) {
  let best = SCALE[0]
  let bestDist = Infinity
  for (const s of SCALE) {
    const d = Math.abs(s - px)
    // 等距时取**更小**的 (更紧) —— 所以用 <= 时不替换
    if (d < bestDist) { bestDist = d; best = s }
  }
  return best
}

const changes = []
const kept = []

for (const abs of walk(STYLES).filter((f) => f.endsWith('.css'))) {
  const rel = relative(STYLES, abs).replace(/\\/g, '/')
  const original = readFileSync(abs, 'utf8')
  let text = original
  // 声明级替换: 只动 padding/margin/gap 家族的 px 字面量
  text = text.replace(
    /(^|[;{\s])(margin|marginTop|marginRight|marginBottom|marginLeft|marginBlock|marginBlockStart|marginBlockEnd|marginInline|marginInlineStart|marginInlineEnd|padding|paddingTop|paddingRight|paddingBottom|paddingLeft|paddingBlock|paddingBlockStart|paddingBlockEnd|paddingInline|paddingInlineStart|paddingInlineEnd|gap|rowGap|columnGap)(\s*:\s*)([^;{}]+)(;?)/g,
    (m, pre, prop, sep, value, post, offset) => {
      if (!SPACING_PROPS.has(prop)) return m
      if (/var\(/.test(value)) return m
      // ⚠️ replace 的回调第一个参数是**匹配到的字符串**, 不是 match 对象 ⇒
      //   m.index 是 undefined (⇒ 行号全变成文件末行)。行号要用**偏移量**参数。
      const line = original.slice(0, offset).split('\n').length
      let touched = false
      const next = value.replace(/-?\d+(?:\.\d+)?px\b/g, (tok) => {
        const n = Number(tok.replace('px', ''))
        if (KEEP.has(tok)) {
          kept.push(`${rel}:${line}  ${prop}: ${value}`)
          return tok
        }
        const target = toScale(Math.abs(n))
        const sign = n < 0 ? '-' : ''
        const out = target === 0 ? '0' : `${sign}${target}px`
        if (out !== tok) touched = true
        return out
      })
      if (!touched) return m
      changes.push(`${rel}:${line}  ${prop}: ${value}  →  ${next}`)
      return `${pre}${prop}${sep}${next}${post}`
    },
  )
  if (WRITE) writeFileSync(abs, text, 'utf8')
}

console.log(`=== 归位 ${changes.length} 处 (${WRITE ? '已写盘' : 'dry-run'}) ===`)
for (const c of changes) console.log('  ' + c)
console.log(`\n=== 例外 (保留原值, 逐条登记) ${kept.length} 处 ===`)
for (const k of kept) console.log('  ' + k)
if (!WRITE) console.log('\n(dry-run) 加 --write 才写盘')
