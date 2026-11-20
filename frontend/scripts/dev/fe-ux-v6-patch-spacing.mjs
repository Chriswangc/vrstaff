#!/usr/bin/env node
/**
 * fe-ux-v6-patch-spacing.mjs — 样式层间距属性**归位到刻度** (UX-v6 评审驳回项)
 *
 * ⭐ 为什么要有这一步 (技术总监 2026-11-21 驳回):
 *   "你把 2px/5px/22px/72px 这类值原样搬进样式层 = 把纪律违例**换个地方
 *   存起来** —— uxv6StyleLiteralGuard 只查行高/时长/字号, 不查间距 ⇒ 这些值
 *   搬进去之后没有任何东西会拦它们, 而且下次有人改刻度会漏改一半。"
 *
 * ── 归位规则 ────────────────────────────────────────────────────────────
 *   刻度 = tokens.css 的 --space-* 一族: 4/8/12/16/20/24/32/40/48 (加 0)
 *   ① 值**正好**落在刻度上 ⇒ 直接写成 `var(--space-N)` (视觉零变化, 且刻度可见);
 *   ② 值不在刻度上 ⇒ 取**最近**的一档, 等距时取**更紧**的一侧
 *      (收紧不会把版面挤破, 放宽可能让窄容器换行);
 *   ③ **尺寸属性** (width/height/minWidth/minHeight/maxWidth) 一律不动 ——
 *      它们不是"元素之间的留白", 不参与间距刻度;
 *   ④ 真正不能动的**逐条登记** (见 EXCEPTED_VALUES), 不许无声无息地留:
 *      · 1px        —— 发丝线级 (描边对齐/像素级微调)
 *      · 负值       —— 居中用的回挪 (margin-top: -2.5px)
 *      · em / %     —— 相对单位, 不是刻度值
 *      · > 48px    —— 大位移 (让位/居中), 刻度表里没有对应档, 硬套会改版式
 *
 * ⚠️⚠️ 属性名必须用 CSS 的 **kebab-case**:
 *   写成 camelCase (marginBottom) 时 `margin-bottom: 6px` 匹配不上
 *   ⇒ 那些声明整条漏过去 (2026-11-21 实测: 首轮 79 处里有一半没被扫到)。
 *
 * 用法: node scripts/dev/fe-ux-v6-patch-spacing.mjs <frontend-root> [--write]
 */
import { readFileSync, writeFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2]
const WRITE = process.argv.includes('--write')
const STYLES = join(FRONTEND, 'src', 'styles')

/** 刻度: --space-* 的值 (含 0)。 */
const SPACE_TOKENS = [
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

/** 例外: 这些值不动 (逐条理由写进交付报告 + 守卫的 EXCEPTIONS)。 */
const EXCEPTED_VALUES = new Set(['1px', '-1px', '-2.5px', '1.2em'])

/** 盒子间距属性 (kebab-case)。 */
const SPACING_PROPS = new Set([
  'margin', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
  'margin-block', 'margin-block-start', 'margin-block-end', 'margin-inline', 'margin-inline-start', 'margin-inline-end',
  'padding', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left',
  'padding-block', 'padding-block-start', 'padding-block-end', 'padding-inline', 'padding-inline-start', 'padding-inline-end',
  'gap', 'row-gap', 'column-gap',
])

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

/**
 * 一个 px 值归位成刻度 token。
 *
 * ⚠️ **已经落在刻度上的值一律不动** (8px / 12px / 20px …):
 *   评审的规矩是"间距属性只许落刻度值或 0" ⇒ 刻度值本身**合规**,
 *   把它们也改成 var() 只是无谓的 diff (全样式层 267 处)。
 * @returns [token, value] 或 null (已经在刻度上 / 无需改)
 */
function toToken(px) {
  let best = null
  let bestDist = Infinity
  // 0 也是刻度上的一档 (清掉留白) ⇒ 参与"最近"比较; 等距时取**更紧**的一侧。
  const cands = [[null, 0], ...SPACE_TOKENS]
  for (const [token, value] of cands) {
    if (value === px) return null          // 已在刻度上 ⇒ 不动
    const d = Math.abs(value - px)
    if (d < bestDist) { bestDist = d; best = [token, value] }   // 等距时保留先遇到的 (= 更紧的一侧)
  }
  return best
}

const changes = []
const kept = []

/**
 * ⭐ 只在**非注释**的部分上做替换。
 *   样式层的注释里写着大量"文字缩进到 28px"这类**说明文字** ——
 *   直接对全文做替换 ⇒ 注释里的数字被当成声明改掉 (2026-11-21 实测踩到)。
 */
function replaceOutsideComments(text, fn) {
  let out = ''
  let last = 0
  const commentRe = /\/\*[\s\S]*?\*\//g
  let cm
  while ((cm = commentRe.exec(text)) !== null) {
    out += fn(text.slice(last, cm.index))
    out += cm[0]
    last = cm.index + cm[0].length
  }
  out += fn(text.slice(last))
  return out
}

for (const abs of walk(STYLES).filter((f) => f.endsWith('.css'))) {
  const rel = relative(STYLES, abs).replace(/\\/g, '/')
  const original = readFileSync(abs, 'utf8')
  let text = original
  text = replaceOutsideComments(text, (chunk) => chunk.replace(
    /(^|[;{\s])(margin|margin-top|margin-right|margin-bottom|margin-left|margin-block|margin-block-start|margin-block-end|margin-inline|margin-inline-start|margin-inline-end|padding|padding-top|padding-right|padding-bottom|padding-left|padding-block|padding-block-start|padding-block-end|padding-inline|padding-inline-start|padding-inline-end|gap|row-gap|column-gap)(\s*:\s*)([^;{}]+)(;?)/g,
    (m, pre, prop, sep, value, post) => {
      if (!SPACING_PROPS.has(prop)) return m
      if (/var\(/.test(value)) return m
      const line = original.slice(0, original.indexOf(chunk)).split('\n').length
      let touched = false
      const next = value.replace(/(-?\d+(?:\.\d+)?)(px|em|rem|%)?\b/g, (tok, num, unit) => {
        if (!unit) return tok
        if (EXCEPTED_VALUES.has(tok)) {
          kept.push(`${rel}  ${prop}: ${value}   (${tok})`)
          return tok
        }
        if (unit !== 'px') {
          kept.push(`${rel}  ${prop}: ${value}   (${tok} 相对单位)`)
          return tok
        }
        const n = Number(num)
        if (n < 0) {
          kept.push(`${rel}  ${prop}: ${value}   (${tok} 负值)`)
          return tok
        }
        if (n > 48) {
          kept.push(`${rel}  ${prop}: ${value}   (${tok} 大位移)`)
          return tok
        }
        const hit = toToken(n)
        if (!hit) return tok            // 已在刻度上 ⇒ 不动
        const [token, value2] = hit
        const out = value2 === 0 ? '0' : `var(${token})`
        if (out !== tok) touched = true
        return out
      })
      if (!touched) return m
      changes.push(`${rel}  ${prop}: ${value}  →  ${next}`)
      return `${pre}${prop}${sep}${next}${post}`
    },
  ))
  if (WRITE) writeFileSync(abs, text, 'utf8')
}

console.log(`=== 归位 ${changes.length} 处 (${WRITE ? '已写盘' : 'dry-run'}) ===`)
for (const c of changes) console.log('  ' + c)
console.log(`\n=== 例外 (保留原值, 逐条登记) ${kept.length} 处 ===`)
for (const k of kept) console.log('  ' + k)
if (!WRITE) console.log('\n(dry-run) 加 --write 才写盘')
