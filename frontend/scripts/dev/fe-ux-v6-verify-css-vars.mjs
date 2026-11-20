#!/usr/bin/env node
/** fe-ux-v6-verify-css-vars.mjs — 样式层用到的每个 var(--x) 都必须在 tokens.css 的 :root 里定义 (只读) */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

const FRONTEND = process.argv[2] || process.cwd()
const STYLES = join(FRONTEND, 'src', 'styles')

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const tokensCss = readFileSync(join(STYLES, 'tokens.css'), 'utf8')
const rootBlock = tokensCss.match(/:root\s*\{([^{}]*)\}/)[1]
const defined = new Set([...rootBlock.matchAll(/--([a-zA-Z0-9-]+)\s*:/g)].map((m) => `--${m[1]}`))

const missing = []
let used = 0
/**
 * ⭐ **运行时变量**不是 token: 它们由 JS/CSS 在**具体元素上**赋值,
 *   tokens.css 的 :root 里当然没有 ⇒ 不能算"未定义"。
 *   · --fe-* : theme/cssVars.ts 的约定 (只有设了值的那个元素才有)
 *   · 其余  : 场景/布局的逐实例变量 (办公室缩放、抽屉让位、网格适配…)
 */
const RUNTIME = /^(?:--fe-|--office-fit-|--msgdock-bottom$|--stagger$|--dag-fit-)/

for (const abs of walk(STYLES).filter((f) => f.endsWith('.css'))) {
  const text = readFileSync(abs, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
  for (const m of text.matchAll(/var\(\s*(--[a-zA-Z0-9-]+)/g)) {
    used += 1
    if (defined.has(m[1])) continue
    if (RUNTIME.test(m[1])) continue
    missing.push(`${abs.replace(FRONTEND, '')}: ${m[1]}`)
  }
}
console.log(`样式层 var() 引用 ${used} 处, tokens.css :root 定义 ${defined.size} 个`)
if (missing.length) {
  console.log(`❌ 未定义也不是运行时变量的 token ${missing.length} 处:`)
  for (const x of [...new Set(missing)]) console.log('  ' + x)
  process.exit(1)
}
console.log('✅ 样式层用到的 token 全部有定义 (运行时变量除外)')
