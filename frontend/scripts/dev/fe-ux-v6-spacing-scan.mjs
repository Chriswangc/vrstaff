#!/usr/bin/env node
/**
 * fe-ux-v6-spacing-scan.mjs — 样式层里**间距属性**的取值分布 (只读)
 *
 * ⭐ 为什么要有它:
 *   技术总监 2026-11-21 驳回"字符串形态 px 间距原样搬进样式层", 并要求
 *   "样式层里的间距属性只许落刻度值或 0"。⇒ 先量清现状: 这条纪律若要
 *   **全层**适用, 需要改多少处; 若只适用于本批收编的那些, 范围是多少。
 *
 * 用法: node fe-ux-v6-spacing-scan.mjs <frontend-root> [--only-batch]
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2] || process.cwd()
const STYLES = join(FRONTEND, 'src', 'styles')

/** 刻度 (技术总监点名的那一档): 0 / 4 / 8 / 12 / 16 / 24 / 32 / 48 */
const SCALE = new Set([0, 4, 8, 12, 16, 20, 24, 32, 40, 48])

/**
 * 间距属性 = **盒子间距** (元素与元素/内容之间的留白)。
 * ⚠️ 不含 top/right/bottom/left/inset —— 那是**定位偏移** (百分比居多),
 *    不是"间距", 与 --space-* 刻度无关。
 * ⚠️⚠️ 属性名必须用 CSS 的 **kebab-case** 写法: 写成 camelCase
 *   (marginBottom) 时 `margin-bottom: 6px` 匹配不上 ⇒ 那些声明整条漏过去
 *   (2026-11-21 实测踩过: 守卫半瞎, 79 处里有一半根本没进视野)。
 */
const SPACING_PROPS = new Set([
  'margin', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
  'margin-block', 'margin-block-start', 'margin-block-end', 'margin-inline', 'margin-inline-start', 'margin-inline-end',
  'padding', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left',
  'padding-block', 'padding-block-start', 'padding-block-end', 'padding-inline', 'padding-inline-start', 'padding-inline-end',
  'gap', 'row-gap', 'column-gap',
])

/** 尺寸属性 (保留 px, 与间距同判但结论相反)。 */
const SIZE_PROPS = new Set([
  'width', 'height', 'minWidth', 'minHeight', 'maxWidth', 'maxHeight',
  'flexBasis', 'size', 'blockSize', 'inlineSize',
])

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

/** 一条声明的值是不是纯刻度值 (允许 0 / 刻度 px / 刻度 rem?)。 */
function spacingVerdict(value) {
  const parts = value.split(/\s+/).filter(Boolean)
  if (!parts.length) return { ok: true, reason: '空' }
  for (const p of parts) {
    if (p === '0' || p === '0px') continue
    const m = /^(-?\d+(?:\.\d+)?)px$/.exec(p)
    if (m) {
      const n = Number(m[1])
      if (SCALE.has(n)) continue
      return { ok: false, reason: `${p} (非刻度)` }
    }
    if (/^var\(/.test(p)) continue // token 化的间距 ⇒ 不判
    if (p === 'auto' || p === 'inherit' || p === 'initial' || p === 'unset') continue
    if (p === 'thin' || p === 'medium' || p === 'thick') continue
    return { ok: false, reason: `${p} (非 px 刻度)` }
  }
  return { ok: true, reason: '刻度内' }
}

const rows = []
for (const abs of walk(STYLES).filter((f) => f.endsWith('.css'))) {
  const raw = readFileSync(abs, 'utf8')
  const text = raw.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
  const rel = relative(STYLES, abs).replace(/\\/g, '/')
  // 找规则头 (选择器) + 规则体
  const ruleRe = /([^{}]+)\{([^{}]*)\}/g
  let m
  while ((m = ruleRe.exec(text)) !== null) {
    const selector = m[1].trim().split('\n').pop().trim()
    const body = m[2]
    const line = text.slice(0, m.index).split('\n').length
    for (const dm of body.matchAll(/([-a-zA-Z]+)\s*:\s*([^;]+);/g)) {
      const prop = dm[1]
      const value = dm[2].trim()
      if (!SPACING_PROPS.has(prop)) continue
      if (SIZE_PROPS.has(prop)) continue
      const v = spacingVerdict(value)
      rows.push({ file: rel, line, selector, prop, value, ok: v.ok, reason: v.reason })
    }
  }
}

const bad = rows.filter((r) => !r.ok)
const byFile = {}
for (const r of bad) byFile[r.file] = (byFile[r.file] ?? 0) + 1

console.log(`样式层间距声明共 ${rows.length} 处, 其中非刻度 ${bad.length} 处`)
console.log('按文件:')
for (const [f, n] of Object.entries(byFile).sort((a, b) => b[1] - a[1])) console.log(`  ${f}: ${n}`)
console.log('\n按取值 (前 30):')
const byVal = {}
for (const r of bad) byVal[`${r.prop}: ${r.value}`] = (byVal[`${r.prop}: ${r.value}`] ?? 0) + 1
for (const [v, n] of Object.entries(byVal).sort((a, b) => b[1] - a[1]).slice(0, 30)) console.log(`  ${n} × ${v}`)

// 导出明细
const out = process.argv[3]
if (out) {
  const { writeFileSync } = await import('node:fs')
  writeFileSync(out, bad.map((r) => `${r.file}:${r.line}  ${r.selector}  { ${r.prop}: ${r.value}; }`).join('\n'), 'utf8')
  console.log(`\n明细 → ${out}`)
}
