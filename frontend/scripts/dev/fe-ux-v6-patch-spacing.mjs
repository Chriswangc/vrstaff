#!/usr/bin/env node
/**
 * fe-ux-v6-patch-spacing.mjs — 样式层间距属性**归位到刻度** (UX-v6 评审驳回项)
 *
 * ⭐ 为什么要有这一步 (技术总监 2026-11-21 驳回):
 *   "你把 2px/5px/22px/72px 这类值原样搬进样式层 = 把纪律违例**换个地方
 *   存起来** —— uxv6StyleLiteralGuard 只查行高/时长/字号, 不查间距 ⇒ 这些值
 *   搬进去之后没有任何东西会拦它们, 而且下次有人改刻度会漏改一半。"
 *
 * ── 归位规则 (唯一出处: fe-ux-v6-spacing-map.mjs) ───────────────────────
 *   ① 值**正好**落在刻度上 ⇒ 不动 (它本来就合规);
 *   ② 值不在刻度上 ⇒ 取**最近**的一档, 等距时取**更宽**的一侧
 *      (评审 22:55 的列举顺序: 2px→4px · 22px→24px · 10px→12px · 6px→8px);
 *   ③ **尺寸属性** (width/height/minWidth/minHeight/maxWidth) 一律不动 ——
 *      它们不是"元素之间的留白", 不参与间距刻度 (评审 (b));
 *   ④ 真正不能动的**逐条登记** (1px 发丝线 / 负值 / 相对单位 / >48px 的大位移),
 *      不许无声无息地留。
 *
 * ⚠️⚠️ 属性名必须用 CSS 的 **kebab-case**:
 *   写成 camelCase (marginBottom) 时 `margin-bottom: 6px` 匹配不上
 *   ⇒ 那些声明整条漏过去 (2026-11-21 实测: 首轮 79 处里有一半没被扫到)。
 *
 * 用法: node scripts/dev/fe-ux-v6-patch-spacing.mjs <frontend-root> [--write]
 */
import { readFileSync, writeFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { SPACE_TOKENS, EXCEPTED_VALUES, SPACING_PROPS, toToken } from './fe-ux-v6-spacing-map.mjs'

const FRONTEND = process.argv[2]
const WRITE = process.argv.includes('--write')
const STYLES = join(FRONTEND, 'src', 'styles')

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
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

const PROP_RE = new RegExp(
  `(^|[;{\\s])(${Array.from(SPACING_PROPS).join('|')})(\\s*:\\s*)([^;{}]+)(;?)`,
  'g',
)

for (const abs of walk(STYLES).filter((f) => f.endsWith('.css'))) {
  const rel = relative(STYLES, abs).replace(/\\/g, '/')
  const original = readFileSync(abs, 'utf8')
  let text = original
  text = replaceOutsideComments(text, (chunk) =>
    chunk.replace(PROP_RE, (m, pre, prop, sep, value, post) => {
      if (!SPACING_PROPS.has(prop)) return m
      if (/var\(/.test(value)) return m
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
    }),
  )
  if (WRITE) writeFileSync(abs, text, 'utf8')
}

console.log(`=== 归位 ${changes.length} 处 (${WRITE ? '已写盘' : 'dry-run'}) ===`)
for (const c of changes) console.log('  ' + c)
console.log(`\n=== 例外 (保留原值, 逐条登记) ${kept.length} 处 ===`)
for (const k of kept) console.log('  ' + k)
if (!WRITE) console.log('\n(dry-run) 加 --write 才写盘')
