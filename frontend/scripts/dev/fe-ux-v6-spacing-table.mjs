#!/usr/bin/env node
/**
 * fe-ux-v6-spacing-table.mjs — 生成交付报告里的「间距归位」表 (按取值聚拢)
 *
 * ⭐ 映射规则**不在这里另写一份** ⇒ 从 fe-ux-v6-spacing-map.mjs import
 *   (2026-11-21 实测踩过: 表脚本与归位脚本各写一份"最近刻度"算法,
 *    改了规则只改一处 ⇒ 表和实际落地对不上)。
 *
 * ⭐ 为什么按取值聚拢而不是逐条列 120 行:
 *   交付报告要能被人**核对**, 不是被人读完 —— 逐条 120 行没人看,
 *   聚成"哪些值变成了什么"反而能一眼看出偏差分布。
 *   (完整的逐条清单由 fe-ux-v6-patch-spacing.mjs 的 dry-run 输出。)
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { SPACE_TOKENS, EXCEPTED_VALUES, SPACING_PROPS, toToken } from './fe-ux-v6-spacing-map.mjs'

const FRONTEND = process.argv[2]
const STYLES = join(FRONTEND, 'src', 'styles')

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
      if (!SPACING_PROPS.has(prop)) continue
      const value = dm[2].trim()
      // ⚠️ var() 里的 token 名带数字 (--space-1) ⇒ 扫之前先把 var() 摘掉,
      //   否则会把 "1" 当成一个 px 字面量 (同一个坑, 守卫里也踩过)。
      const valueNoVars = value.replace(/var\([^)]*\)/g, 'var')
      for (const tok of valueNoVars.match(/-?\d+(?:\.\d+)?(?:px|em|rem|%)?\b/g) ?? []) {
        if (tok === '0') continue
        if (EXCEPTED_VALUES.has(tok)) continue
        const unit = /[a-z%]+$/.exec(tok)?.[0] ?? 'px'
        if (unit !== 'px') continue
        const n = Number(tok.replace('px', ''))
        // 大位移 (>48px) 与负值是**例外**, 不归位 ⇒ 表里不算它们
        if (n < 0 || n > 48) continue
        const hit = toToken(n)
        if (!hit) continue                      // 已在刻度上
        const [token, target] = hit
        const to = target === 0 ? '0' : `var(${token})`
        const key = `${tok} → ${to}`
        if (!groups.has(key)) groups.set(key, { count: 0, files: new Set(), delta: target - n })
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
  const delta = g.delta
  const sign = delta > 0 ? `+${delta}px` : `${delta}px`
  console.log(`| \`${from}\` | \`${to}\` | ${g.count} | ${sign} | ${[...g.files].join(', ')} |`)
}
console.log(`\n合计 ${rows.reduce((a, [, g]) => a + g.count, 0)} 处非刻度取值`)
