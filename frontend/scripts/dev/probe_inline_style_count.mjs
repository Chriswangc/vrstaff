#!/usr/bin/env node
// probe_inline_style_count.mjs —— 数 `style={{` 属性的真实数量（迁移前 vs 迁移后）。
// 用法：node scripts/dev/probe_inline_style_count.mjs [对照目录]
import { readdirSync, readFileSync, statSync, existsSync } from 'node:fs'
import { join } from 'node:path'

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    const st = statSync(p)
    if (st.isDirectory()) walk(p, out)
    else if (/\.tsx?$/.test(p)) out.push(p)
  }
  return out
}

function countStyleAttrs(root) {
  if (!existsSync(root)) return null
  let n = 0
  for (const f of walk(root)) n += (readFileSync(f, 'utf8').match(/style=\{\{/g) || []).length
  return n
}

const baseline = process.argv[2]
const after = countStyleAttrs(join(process.cwd(), 'src'))
console.log(`迁移后 (src): ${after} 处 style={{`)
if (baseline) {
  const before = countStyleAttrs(baseline)
  if (before !== null) {
    const pct = Math.round((1 - after / before) * 100)
    console.log(`迁移前      : ${before} 处 style={{`)
    console.log(`降幅        : ${before - after} 处 (${pct}%)`)
  }
}
