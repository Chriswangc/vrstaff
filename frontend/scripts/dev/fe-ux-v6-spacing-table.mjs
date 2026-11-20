#!/usr/bin/env node
/**
 * fe-ux-v6-spacing-table.mjs — 生成交付报告里的「间距归位」表 (按取值聚拢)
 *
 * ⭐ 为什么按取值聚拢而不是逐条列 120 行:
 *   交付报告要能被人**核对**, 不是被人读完 —— 逐条 120 行没人看,
 *   聚成"哪些值变成了什么"反而能一眼看出偏差分布。
 *   (完整的逐条清单由 scripts/dev/fe-ux-v6-patch-spacing.mjs 的 dry-run 输出。)
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2]
const STYLES = join(FRONTEND, 'src', 'styles')
const SCALE = new Set([0, 4, 8, 12, 16, 20, 24, 32, 40, 48])
const EXCEPTED = new Set(['1px', '-1px', '-2.5px', '1.2em'])

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const groups = new Map()
for (const abs of walk(STYLES).filter((f) => f.endsWith('.css'))) {
  const rel = relative(STYLES, abs).replace(/\\/g, '/')
  const css = readFileSync(abs, 'utf8').replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
  for (const rm of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    for (const dm of rm[2].matchAll(/([-a-zA-Z]+)\s*:\s*([^;]+)/g)) {
      const prop = dm[1]
      if (!/^(margin|padding|gap|row-gap|column-gap)/.test(prop)) continue
      const value = dm[2].trim()
      // ⚠️ var() 里的 token 名带数字 (--space-1) ⇒ 扫之前先把 var() 摘掉,
      //   否则会把 "1" 当成一个 px 字面量 (同一个坑, 守卫里也踩过)。
      const valueNoVars = value.replace(/var\([^)]*\)/g, 'var')
      for (const tok of valueNoVars.match(/-?\d+(?:\.\d+)?(?:px|em|rem|%)?\b/g) ?? []) {
        if (tok === '0') continue
        if (EXCEPTED.has(tok)) continue
        const unit = /[a-z%]+$/.exec(tok)?.[0] ?? 'px'
        if (unit !== 'px') continue
        const n = Number(tok.replace('px', ''))
        if (SCALE.has(Math.abs(n))) continue
        // 大位移 (>48px) 与负值是**例外**, 不归位 ⇒ 表里不算它们
        if (n < 0 || Math.abs(n) > 48) continue
        // 最近的刻度 (等距取更紧的一侧)
        let best = null
        let bestDist = Infinity
        for (const s of [0, 4, 8, 12, 16, 20, 24, 32, 40, 48]) {
          const d = Math.abs(s - Math.abs(n))
          if (d < bestDist) { bestDist = d; best = s }
        }
        const key = `${tok} → ${best === 0 ? '0' : best + 'px'}`
        if (!groups.has(key)) groups.set(key, { count: 0, files: new Set(), delta: best - n })
        const g = groups.get(key)
        g.count += 1
        g.files.add(rel)
      }
    }
  }
}

const rows = [...groups.entries()].sort((a, b) => b[1].count - a[1].count)
console.log('| 旧值 | 归位到 | 处数 | 视觉差 | 涉及文件 |')
console.log('|---|---|---|---|---|')
for (const [key, g] of rows) {
  const [from, to] = key.split(' → ')
  const delta = Number(to.replace('px', '')) - Number(from.replace('px', ''))
  const sign = delta > 0 ? `+${delta}px` : `${delta}px`
  console.log(`| \`${from}\` | \`${to}\` | ${g.count} | ${sign} | ${[...g.files].join(', ')} |`)
}
console.log(`\n合计 ${rows.reduce((a, [, g]) => a + g.count, 0)} 处非刻度取值`)
