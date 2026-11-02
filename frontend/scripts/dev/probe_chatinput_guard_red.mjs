#!/usr/bin/env node
// probe_chatinput_guard_red.mjs —— 验证 tests/chatInputFixed.test.ts 真的能红。
//
// ⭐ 纪律: 守卫「全绿」不等于「守住了东西」。
//   这条守卫 2026-10-29 改写过 —— 它原本断言源码里的内联样式字面量,
//   T18 把样式搬进 CSS 后, 属性换了住处, 守卫也跟着改写。
//   ⇒ 改写后的守卫必须自己证明: 抽掉 CSS 里的 min-height:0, 它就红。
//   否则它可能只是在断言「CSS 文件里有这么一行」, 与布局是否正确无关。
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'

const CSS = resolve(process.cwd(), 'src/styles/views/chat.css')
const original = readFileSync(CSS, 'utf8')

function runTest() {
  try {
    const out = execFileSync(
      'npx',
      ['vitest', 'run', 'tests/chatInputFixed.test.ts', '--reporter=basic'],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
    )
    return { code: 0, out }
  } catch (e) {
    return { code: e.status ?? 1, out: `${e.stdout ?? ''}${e.stderr ?? ''}` }
  }
}

const MUTATIONS = [
  {
    name: '抽掉滚动区的 min-height:0',
    from: /(\.chat-block-fx-3--[^{]*\{\s*flex:\s*1;\s*)min-height:\s*0;/,
    to: '$1',
  },
  {
    name: '抽掉滚动区的 flex:1',
    from: /(\.chat-block-fx-3--[^{]*\{\s*)flex:\s*1;/,
    to: '$1',
  },
  {
    name: '抽掉滚动区的 overflow-anchor:none',
    from: /(\.chat-block-fx-3--[^{]*\{[^}]*?)overflow-anchor:\s*none;/,
    to: '$1',
  },
]

let allGood = true
for (const m of MUTATIONS) {
  const mutated = original.replace(m.from, m.to)
  if (mutated === original) {
    console.log(`❌ 变异「${m.name}」没匹配上 —— 守卫的锚点已漂, 先修锚点`)
    allGood = false
    continue
  }
  try {
    writeFileSync(CSS, mutated, 'utf8')
    const r = runTest()
    const red = r.code !== 0
    const named = /min-height|flex:1|overflow-anchor|minHeight|flex:\s*1/.test(r.out)
    console.log(`${red ? '✅' : '❌'} 变异「${m.name}」⇒ ${red ? '变红了' : '仍然全绿（守卫没守住）'}`)
    if (!red) allGood = false
    if (red && !named) {
      console.log('   ⚠️ 红了，但看不出是不是因为目标性质 —— 请人工看一眼输出')
    }
  } finally {
    writeFileSync(CSS, original, 'utf8')
  }
}

// 还原后再跑一次: 必须恢复全绿
const final = runTest()
console.log(`还原后：${final.code === 0 ? '✅ 全绿' : '❌ 仍然红 —— 还原没成功'}`)
if (final.code !== 0) allGood = false

console.log(allGood ? '\n全部自证通过。' : '\n有变异没有变红 —— 守卫无效。')
process.exit(allGood ? 0 : 1)
