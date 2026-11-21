#!/usr/bin/env node
/** fe-ux-v6-find-orphans.mjs — 找出源码/测试里还残留的孤儿基础类 (只读) */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2] || process.cwd()
const ORPHANS = (process.argv[3] || '').split(',').filter(Boolean)
const DIRS = (process.argv[4] || 'src').split(',')

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

for (const d of DIRS) {
  const files = walk(join(FRONTEND, d)).filter((f) => /\.tsx?$/.test(f))
  for (const b of ORPHANS) {
    const re = new RegExp(`(?<![A-Za-z0-9_-])${b.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`)
    for (const f of files) {
      if (f.replace(/\\/g, '/').includes('snapshotClassRename')) continue
      const lines = readFileSync(f, 'utf8').split(/\r?\n/)
      lines.forEach((l, i) => {
        if (re.test(l)) console.log(`${b}  ${relative(FRONTEND, f).replace(/\\/g, '/')}:${i + 1}  ${l.trim().slice(0, 140)}`)
      })
    }
  }
}
