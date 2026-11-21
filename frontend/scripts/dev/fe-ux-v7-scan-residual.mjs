#!/usr/bin/env node
/**
 * ============================================================
 * fe-ux-v7-scan-residual.mjs — 样式层残留扫描 (UX-v7 收尾批的证据脚本)
 * ============================================================
 *
 * 回答一个问题: **样式层还剩多少机器生成的类名?**
 *
 * 口径与 UX-v6 阶段一清单 (fe-ux-v6-inventory-css.mjs) **完全一致** ——
 * 直接调用那套判据 (复用 codemod 的 slug 规则), 不另写一套:
 *   a) 机器快照名 (slug 恰好 55 位 = 48 位截断 + 6 位哈希)
 *   b) 名实不符   (规则体与类名双向对账不上)
 *   c) 其它 codemod 风格名 (无哈希, 但仍是"缩写-值"机器串)
 *   ⇒ 本批的验收线: **a = 0 且 b = 0 且 c = 0**
 *
 * 用法: node fe-ux-v7-scan-residual.mjs <frontend-root>
 */

import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/.wtfe10/frontend'
const INVENTORY = join(FRONTEND, 'scripts/dev/fe-ux-v6-inventory-css.mjs')

const tmp = mkdtempSync(join(tmpdir(), 'fe-ux-v7-'))
const out = join(tmp, 'css.json')
execFileSync(process.execPath, [INVENTORY, FRONTEND, out], { encoding: 'utf8' })

const report = JSON.parse(readFileSync(out, 'utf8'))
const t = report.totals

console.log('=== 样式层 codemod 风格类名残留 (UX-v7 收尾批 · 验收扫描) ===')
console.log(JSON.stringify(t, null, 2))

const residual = t.a_machineSnapshot + t.b_nameMismatch + t.c_otherCodemod
console.log(`\n残留合计 (a + b + c) = ${residual}`)

if (residual > 0) {
  console.log('\n⚠️ 残留明细:')
  for (const c of report.unique) {
    if (c.kind === 'not-codemod') continue
    console.log(`  [${c.kind}] ${c.name}  (${c.cssFile}:${c.line})`)
  }
}

/** 样式层里活着的带 -- 的类名 (人写的语义名, 逐条带理由)。 */
const ALLOWED_DASH = [
  'content--composer',
  'dag-block-w--fit',
  'obs-autonomy-readpolicy--blocked',
  'obs-autonomy-readpolicy--ok',
  'obs-autonomy-readpolicy--unknown',
  'page-empty--page',
  'page-empty--panel',
  'side-panel--embedded',
  'side-panel--standalone',
]
const live = new Set()
for (const c of report.unique) {
  if (c.name.includes('--')) live.add(c.name)
}
const unexpected = [...live].filter((n) => !ALLOWED_DASH.includes(n))
console.log(`\n=== 样式层活着的带 -- 的类名 === ${live.size} 条`)
for (const n of [...live].sort()) {
  console.log(`  ${ALLOWED_DASH.includes(n) ? '✓ 白名单' : '✗ 未登记'}  ${n}`)
}
console.log(`\n白名单外的带 -- 类名 = ${unexpected.length}`)

if (residual === 0 && unexpected.length === 0) {
  console.log('\n✅ 样式层残留哈希样/机器串类名 = 0')
} else {
  console.log('\n❌ 仍有残留')
  process.exit(2)
}
