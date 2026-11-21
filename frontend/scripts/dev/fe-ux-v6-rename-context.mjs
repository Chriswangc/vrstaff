#!/usr/bin/env node
/**
 * fe-ux-v6-rename-context.mjs — 打印 a+b 改名目标的使用点上下文 (人工核对语义名)
 *
 * 用法: node fe-ux-v6-rename-context.mjs <frontend-root> <css.json> <out.txt>
 */
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs'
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
for (const f of css.cssFiles) for (const c of f.classes) if (!map.has(c.name)) map.set(c.name, c.kind)
const targets = [...map.entries()]
  .filter(([, kind]) => kind === 'a-machine-snapshot' || kind === 'b-name-mismatch')
  .map(([name]) => name)

const files = walk(join(FRONTEND, 'src')).filter((f) => /\.tsx?$/.test(f))
const testFiles = walk(join(FRONTEND, 'tests')).filter((f) => /\.tsx?$/.test(f))
const e2eFiles = walk(join(FRONTEND, 'e2e')).filter((f) => /\.tsx?$/.test(f))

const out = []
for (const name of targets) {
  const re = new RegExp(`(?<![A-Za-z0-9_-])${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`)
  const hits = []
  for (const f of [...files, ...testFiles, ...e2eFiles]) {
    const lines = readFileSync(f, 'utf8').split(/\r?\n/)
    lines.forEach((l, i) => {
      if (re.test(l)) hits.push(`  ${relative(FRONTEND, f).replace(/\\/g, '/')}:${i + 1}  ${l.trim().slice(0, 150)}`)
    })
  }
  out.push(`### ${name}  (${hits.length})`)
  out.push(...hits)
}
writeFileSync(process.argv[4], out.join('\n'), 'utf8')
console.log(`写出 ${out.length} 行 → ${process.argv[4]}`)
