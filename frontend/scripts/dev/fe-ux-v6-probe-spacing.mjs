#!/usr/bin/env node
/**
 * fe-ux-v6-probe-spacing.mjs — 验证 tests/uxv6SpacingGuard.test.ts 真的能红。
 *
 * ⭐ 纪律: 守卫「全绿」不等于「守住了东西」。
 *   本守卫守的是"间距属性只许落刻度值或 0" —— 它必须能证明:
 *   ① 塞一个刻度外的值 (margin: 22px) ⇒ 红;
 *   ② 把已归位的值改回去 (gap: 4px → 6px) ⇒ 红;
 *   ③ 删掉一条例外登记 ⇒ "登记悬空" 红 (登记失效 = 那个值没人管了)。
 *
 * 用法: node scripts/dev/fe-ux-v6-probe-spacing.mjs
 * 退出码: 0 = 全部变异都打红且还原后全绿; 1 = 有变异没打红 (守卫无效)
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'

const TEST = 'tests/uxv6SpacingGuard.test.ts'
const CSS = resolve(process.cwd(), 'src/styles/views/chat.css')
const GUARD = resolve(process.cwd(), 'tests/uxv6SpacingGuard.test.ts')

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

const cssOriginal = readFileSync(CSS, 'utf8')
const guardOriginal = readFileSync(GUARD, 'utf8')

/** 每个变异: [名字, 改哪个文件, 从, 到, 期望关键词] */
const MUTATIONS = [
  {
    name: '在样式层塞一个 margin: 22px (评审点名的那个例子)',
    file: CSS,
    from: '.tp-detail-row\n{\n  display: flex;',
    to: '.tp-detail-row\n{\n  margin: 22px;\n  display: flex;',
    expect: /没有登记|22px/,
  },
  {
    name: '把已归位的 gap 又写回刻度外的 6px',
    file: CSS,
    from: '.tp-process-header\n{\n  font-size: var(--text-xs);',
    to: '.tp-process-header\n{\n  gap: 6px;\n  font-size: var(--text-xs);',
    expect: /没有登记|6px/,
  },
  {
    name: '删掉一条例外登记 ⇒ 登记悬空 (那个值没人管了)',
    file: GUARD,
    from: `  'views/chat.css:.tp-prob-row:padding:1px 0':
    '概率分布的行: 同上 (一行一个概率条, 0 会让相邻两行的条贴在一起) ⇒ 保留',
`,
    to: '',
    expect: /没有登记|悬空|例外登记/,
  },
]

let allGood = true

const base = runTest()
console.log(
  `${base.code === 0 ? '✅' : '❌'} 基线 (未变异): ${base.code === 0 ? '全绿' : '就是红的 —— 先修基线'}`,
)
if (base.code !== 0) {
  console.log(base.out.split('\n').slice(-40).join('\n'))
  allGood = false
}

for (const m of MUTATIONS) {
  const original = m.file === CSS ? cssOriginal : guardOriginal
  const mutated = original.replace(m.from, m.to)
  if (mutated === original) {
    console.log(`❌ 变异「${m.name}」没匹配上 —— 守卫的锚点已漂, 先修锚点`)
    allGood = false
    continue
  }
  try {
    writeFileSync(m.file, mutated, 'utf8')
    const r = runTest()
    const red = r.code !== 0
    const named = m.expect.test(r.out)
    console.log(`${red ? '✅' : '❌'} 变异「${m.name}」⇒ ${red ? '变红了' : '仍然全绿（守卫没守住）'}`)
    if (!red) allGood = false
    if (red && !named) {
      console.log('   ⚠️ 红了，但输出里认不出目标性质 —— 请人工看一眼')
    }
  } finally {
    writeFileSync(m.file, original, 'utf8')
  }
}

const final = runTest()
console.log(`${final.code === 0 ? '✅' : '❌'} 还原后: ${final.code === 0 ? '全绿' : '仍然红 —— 还原没成功'}`)
if (final.code !== 0) allGood = false

console.log(allGood ? '\n全部自证通过。' : '\n有变异没有变红 —— 守卫无效。')
process.exit(allGood ? 0 : 1)
