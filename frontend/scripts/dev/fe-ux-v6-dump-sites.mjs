#!/usr/bin/env node
/**
 * fe-ux-v6-dump-sites.mjs — 打印 `style={...}` 站点所在的 JSX 开标签
 * (阶段二 P2 搬迁用: 要知道每个站点是否**已经有** className, 才能决定是替换还是合并)。
 *
 * 用法: node fe-ux-v6-dump-sites.mjs <frontend-root> [fileFilter]
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/.wtfe8/frontend'
const FILTER = process.argv[3] || ''
const SRC = join(FRONTEND, 'src')

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (name.endsWith('.tsx')) out.push(p)
  }
  return out
}

for (const abs of walk(SRC)) {
  const rel = relative(FRONTEND, abs).replace(/\\/g, '/')
  if (FILTER && !rel.includes(FILTER)) continue
  const text = readFileSync(abs, 'utf8')
  const lines = text.split(/\r?\n/)
  // 找 `<Tag ... >` 开标签 (含跨行), 里面出现 style={
  const tagRe = /<[A-Za-z][A-Za-z0-9.]*((?:\s+[^<>]*?)?)\/?>/g
  let m
  while ((m = tagRe.exec(text)) !== null) {
    const attrs = m[1]
    if (!/style=\{\s*(styles\.|const|merged|\w+Style)/.test(attrs)) continue
    const line = text.slice(0, m.index).split('\n').length
    const hasClass = /className=/.test(attrs)
    const oneLine = m[0].replace(/\s+/g, ' ')
    console.log(`${rel}:${line}  hasClass=${hasClass ? 'Y' : 'N'}  ${oneLine.slice(0, 200)}`)
  }
  void lines
}
