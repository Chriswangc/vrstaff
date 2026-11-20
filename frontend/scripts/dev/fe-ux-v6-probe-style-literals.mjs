#!/usr/bin/env node
/**
 * fe-ux-v6-probe-style-literals.mjs — 验证 tests/uxv6StyleLiteralGuard.test.ts 真的能红。
 *
 * ⭐ 纪律: 守卫「全绿」不等于「守住了东西」。
 *   本守卫守的是"样式层不许留行高/时长/字号字面量" ——
 *   如果它只是"扫了一遍没报错", 那它可能在扫一个空集合 (假绿)。
 *   ⇒ 每条判据都必须自己证明: 把字面量放回去, 它就红。
 *
 * 用法: node scripts/dev/fe-ux-v6-probe-style-literals.mjs
 * 退出码: 0 = 全部变异都打红且还原后全绿; 1 = 有变异没打红 (守卫无效)
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'

const TEST = 'tests/uxv6StyleLiteralGuard.test.ts'

/** 变异: 把 token 化的地方改回字面量, 守卫必须变红。 */
const MUTATIONS = [
  {
    name: '行高写回字面量 (office.css 状态说明 1.6)',
    file: 'src/styles/office.css',
    from: /(\.office-state-caption\s*\{\s*font-weight:\s*500;\s*line-height:\s*)var\(--leading-body\)/,
    to: '$11.6',
    expect: /line-height/,
  },
  {
    name: '行高写回 px 字面量 (app.css 相关度 chip 16px)',
    file: 'src/styles/views/app.css',
    from: /(\.ant-tag\.fe-tag-cap\s*\{[^}]*?line-height:\s*)var\(--leading-body\)/,
    to: '$116px',
    expect: /line-height/,
  },
  {
    name: '动画时长写回字面量 (tokens.css 骨架微光 1.4s)',
    file: 'src/styles/tokens.css',
    from: /(animation:\s*skeleton-shimmer\s+)var\(--loop-shimmer\)/,
    to: '$11.4s',
    expect: /时长/,
  },
  {
    name: '动画延迟写回字面量 (tokens.css 交错步长 40ms)',
    file: 'src/styles/tokens.css',
    from: /(animation-delay:\s*calc\(var\(--stagger, 0\) \* )var\(--stagger-step\)/,
    to: '$140ms',
    expect: /时长/,
  },
  {
    name: '过渡时长写回字面量 (shell.css visibility 0s)',
    file: 'src/styles/shell.css',
    from: /(visibility\s+)var\(--motion-instant\)( linear var\(--motion-base\);)/,
    to: '$10s$2',
    expect: /时长/,
  },
  {
    name: '字号写回 px 字面量 (tokens.css Markdown code 0.875em → 13px)',
    file: 'src/styles/tokens.css',
    from: /(\.markdown-body code\s*\{[^}]*?font-size:\s*)0\.875em/,
    to: '$113px',
    expect: /font-size/,
  },
]

function runTest() {
  try {
    const out = execFileSync(
      'npx',
      ['vitest', 'run', TEST, '--reporter=basic'],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], cwd: resolve(process.cwd()) },
    )
    return { code: 0, out }
  } catch (e) {
    return { code: e.status ?? 1, out: `${e.stdout ?? ''}${e.stderr ?? ''}` }
  }
}

const originals = new Map()
for (const m of MUTATIONS) {
  const p = resolve(process.cwd(), m.file)
  if (!originals.has(p)) originals.set(p, readFileSync(p, 'utf8'))
}

let allGood = true

// 还原态必须先绿 (否则"变异打红"说明不了什么)
const base = runTest()
console.log(`${base.code === 0 ? '✅' : '❌'} 基线 (未变异): ${base.code === 0 ? '全绿' : '就是红的 —— 先修基线'}`)
if (base.code !== 0) {
  console.log(base.out.split('\n').slice(-40).join('\n'))
  allGood = false
}

for (const m of MUTATIONS) {
  const p = resolve(process.cwd(), m.file)
  const original = originals.get(p)
  const mutated = original.replace(m.from, m.to)
  if (mutated === original) {
    console.log(`❌ 变异「${m.name}」没匹配上 —— 守卫的锚点已漂, 先修锚点`)
    allGood = false
    continue
  }
  try {
    writeFileSync(p, mutated, 'utf8')
    const r = runTest()
    const red = r.code !== 0
    const named = m.expect.test(r.out)
    console.log(
      `${red ? '✅' : '❌'} 变异「${m.name}」⇒ ${red ? '变红了' : '仍然全绿（守卫没守住）'}`,
    )
    if (!red) allGood = false
    if (red && !named) {
      console.log('   ⚠️ 红了，但输出里认不出目标性质 —— 请人工看一眼')
    }
  } finally {
    writeFileSync(p, original, 'utf8')
  }
}

// 还原后再跑一次: 必须恢复全绿
const final = runTest()
console.log(`${final.code === 0 ? '✅' : '❌'} 还原后: ${final.code === 0 ? '全绿' : '仍然红 —— 还原没成功'}`)
if (final.code !== 0) allGood = false

console.log(allGood ? '\n全部自证通过。' : '\n有变异没有变红 —— 守卫无效。')
process.exit(allGood ? 0 : 1)
