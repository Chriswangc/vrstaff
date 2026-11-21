#!/usr/bin/env node
/** fe-ux-v6-dump-rules.mjs — 打印若干规则当前的规则体 (只读) */
import { readFileSync } from 'node:fs'

const file = process.argv[2]
const sels = process.argv.slice(3)
const s = readFileSync(file, 'utf8')
for (const sel of sels) {
  const i = s.indexOf('\n' + sel + '\n')
  if (i < 0) { console.log(sel + '  NOT FOUND'); continue }
  const end = s.indexOf('\n}', i)
  console.log('=== ' + sel + ' ===')
  console.log(s.slice(i + 1, end + 2).trim())
}
