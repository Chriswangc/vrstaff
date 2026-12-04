#!/usr/bin/env node
/**
 * fe-ux-v6-rename-plan.mjs — P3 (B 组) 改名计划: 基础类 / e2e 前缀口径 / 引用点
 *
 * ⭐ 为什么要有这一步 (2026-11-20 技术总监的真实事故):
 *   "旧类名 0 残留" 只查**完整旧名**是不够的 —— e2e 里常写**前缀选择器**
 *   (`.docperm-box-p` 指向的是旧名 `docperm-box-p--p-12-…` 的前半截)
 *   ⇒ 完整旧名查不到它, 浏览器级用例却一直红。
 *   ⇒ 改名之前必须先把每个旧名的**基础类**算出来, 并确认:
 *     ① 这个基础类**自己有没有规则** (有 ⇒ 它是合法的公共类, 不拦)
 *     ② e2e 里**有没有**用 `.基础类` 做选择器 (有 ⇒ 改名后必须一起改)
 *
 * 用法: node fe-ux-v6-rename-plan.mjs <frontend-root> <css.json>
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2]
const css = JSON.parse(readFileSync(process.argv[3], 'utf8'))

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const map = new Map()
for (const f of css.cssFiles) {
  for (const c of f.classes) if (!map.has(c.name)) map.set(c.name, c.kind)
}
const targets = [...map.entries()]
  .filter(([, kind]) => kind === 'a-machine-snapshot' || kind === 'b-name-mismatch')
  .map(([name]) => name)

const CSS_BLOB = css.cssFiles.map((f) => readFileSync(join(FRONTEND, f.file), 'utf8')).join('\n')
const e2eFiles = walk(join(FRONTEND, 'e2e')).filter((f) => /\.tsx?$/.test(f))
const e2eBlob = e2eFiles.map((f) => readFileSync(f, 'utf8')).join('\n')

const rows = []
for (const name of targets) {
  const base = name.slice(0, name.indexOf('--'))
  const hasRule = new RegExp(`\\.${base}(?![A-Za-z0-9_-])`).test(CSS_BLOB)
  const e2eRe = new RegExp(`\\.${base}(?![A-Za-z0-9_-])`, 'g')
  const e2eHits = []
  for (const f of e2eFiles) {
    const t = readFileSync(f, 'utf8')
    for (const h of t.matchAll(e2eRe)) {
      const ln = t.slice(0, h.index).split('\n').length
      e2eHits.push(`${relative(FRONTEND, f).replace(/\\/g, '/')}:${ln}`)
    }
  }
  // 完整旧名在 e2e 里的引用
  const fullRe = new RegExp(`(?<![A-Za-z0-9_-])${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`, 'g')
  const fullHits = []
  for (const f of e2eFiles) {
    const t = readFileSync(f, 'utf8')
    for (const h of t.matchAll(fullRe)) {
      const ln = t.slice(0, h.index).split('\n').length
      fullHits.push(`${relative(FRONTEND, f).replace(/\\/g, '/')}:${ln}`)
    }
  }
  rows.push({ name, base, hasRule, e2eHits, fullHits })
}

const out = []
out.push(`a+b 改名目标 ${rows.length} 条`)
out.push('')
out.push('基础类**自己有规则** ⇒ 合法公共类 (改名后 e2e 仍可写 .基础类):')
out.push('  ' + rows.filter((r) => r.hasRule).map((r) => r.base).join(', '))
out.push('')
out.push('基础类**没有规则** ⇒ 改名后 e2e 不许再出现 .基础类 (否则选择器永远匹配不到):')
for (const r of rows.filter((x) => !x.hasRule)) {
  const hits = [...r.e2eHits, ...r.fullHits]
  out.push(`  ${r.base.padEnd(24)} e2e引用=${hits.length ? hits.join(', ') : '0'}`)
}
const conflicts = rows.filter((r) => r.e2eHits.length > 0 || r.fullHits.length > 0)
out.push('')
out.push(conflicts.length ? `⚠️ e2e 有引用的 ${conflicts.length} 条 —— 改名时必须同步改 e2e:` : '✅ e2e 里 0 引用 (完整名与前缀都没有)')

const text = out.join('\n')
if (process.argv[4]) {
  const { writeFileSync } = await import('node:fs')
  writeFileSync(process.argv[4], text, 'utf8')
}
console.log(text)
