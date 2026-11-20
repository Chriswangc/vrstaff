#!/usr/bin/env node
/**
 * fe-ux-v6-usage.mjs —— 找 codemod 风格类名在 TSX / 单测 / e2e 里的使用点 (含上下文),
 * 供阶段一拟语义名时判断"这是什么元素"。
 * 只读。用法: node fe-ux-v6-usage.mjs <frontend-root> <classes.json> <out.json>
 */
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2]
const classesJson = JSON.parse(readFileSync(process.argv[3], 'utf8'))
const out = process.argv[4]

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    let st
    try { st = statSync(p) } catch { continue }   // 断链/已被删的目录
    if (st.isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const files = walk(FRONTEND).filter((f) => /\.(ts|tsx)$/.test(f) && !f.includes('node_modules'))
const targets = classesJson.unique
  .filter((c) => c.kind !== 'not-codemod')
  .map((c) => c.name)

const usage = {}
for (const t of targets) usage[t] = []

for (const abs of files) {
  const rel = relative(FRONTEND, abs).replace(/\\/g, '/')
  const lines = readFileSync(abs, 'utf8').split('\n')
  lines.forEach((line, i) => {
    for (const t of targets) {
      // 边界匹配: 前后不能再有类名字符, 否则 'a' 会命中 'abc'
      const re = new RegExp(`(?<![A-Za-z0-9_-])${t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`)
      if (!re.test(line)) continue
      // 上下文: 该行 + 前后各 2 行 (截断)
      const from = Math.max(0, i - 2)
      const ctx = lines.slice(from, Math.min(lines.length, i + 3))
        .map((l, k) => (from + k === i ? '> ' : '  ') + l.trim())
        .join('\n')
      usage[t].push({ file: rel, line: i + 1, ctx: ctx.slice(0, 600) })
    }
  })
}

const summary = {}
for (const t of targets) {
  const byFile = {}
  for (const u of usage[t]) byFile[u.file] = (byFile[u.file] || 0) + 1
  summary[t] = { count: usage[t].length, files: byFile, hits: usage[t] }
}
writeFileSync(out, JSON.stringify(summary, null, 2), 'utf8')
console.log(`类名 ${targets.length} 个; 有使用点的 ${Object.values(summary).filter((s) => s.count).length} 个; 零引用的 ${Object.values(summary).filter((s) => !s.count).length} 个`)
