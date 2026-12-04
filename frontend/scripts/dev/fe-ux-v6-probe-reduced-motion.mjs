#!/usr/bin/env node
/**
 * fe-ux-v6-probe-reduced-motion.mjs — 验证 tests/uxv6ReducedMotionGuard.test.ts 真的能红。
 *
 * ⭐ 纪律: 守卫「全绿」不等于「守住了东西」。
 *   本守卫守的是"带动画的规则必须在 reduced-motion 块里有同选择器的关停" ——
 *   如果它只是"扫了一遍没报错", 那它可能在扫一个空集合 (假绿)。
 *   ⇒ 每个判据都要自己证明: 把关停破坏掉, 它就红。
 *
 * 用法: node scripts/dev/fe-ux-v6-probe-reduced-motion.mjs
 * 退出码: 0 = 全部变异都打红且还原后全绿; 1 = 有变异没打红 (守卫无效)
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'

const TEST = 'tests/uxv6ReducedMotionGuard.test.ts'
const CSS = resolve(process.cwd(), 'src/styles/tokens.css')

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

/** 每个变异: [名字, 从, 到, 期望输出里出现的关键词] */
const MUTATIONS = [
  {
    name: '把 .ant-x-welcome 的关停整条删掉',
    from: `  .ant-x-welcome,
  .sources-panel {
    animation: none !important;
    opacity: 1;
    transform: none;
  }`,
    to: `  .sources-panel {
    animation: none !important;
    opacity: 1;
    transform: none;
  }`,
    expect: /没有同选择器|ant-x-welcome/,
  },
  {
    name: '把 .sources-panel 的关停改成"没真关停"(去掉 animation: none)',
    from: `  .ant-x-welcome,
  .sources-panel {
    animation: none !important;
    opacity: 1;
    transform: none;
  }`,
    to: `  .ant-x-welcome,
  .sources-panel {
    opacity: 1;
    transform: none;
  }`,
    expect: /没有真的关停|sources-panel/,
  },
  {
    name: '把 .fe-animation 的静态终态删掉 (只关动画 ⇒ 元素停在第一帧)',
    from: `  .fe-animation {
    animation: none !important;
    /* 交接三点: 静止成"常亮的三个点" (不再是跳动的波) */
    opacity: 0.55;
    transform: scale(1);
  }`,
    to: `  .fe-animation {
    animation: none !important;
  }`,
    expect: /静态终态|fe-animation/,
  },
]

const original = readFileSync(CSS, 'utf8')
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
    const named = m.expect.test(r.out)
    console.log(`${red ? '✅' : '❌'} 变异「${m.name}」⇒ ${red ? '变红了' : '仍然全绿（守卫没守住）'}`)
    if (!red) allGood = false
    if (red && !named) {
      console.log('   ⚠️ 红了，但输出里认不出目标性质 —— 请人工看一眼')
    }
  } finally {
    writeFileSync(CSS, original, 'utf8')
  }
}

const final = runTest()
console.log(`${final.code === 0 ? '✅' : '❌'} 还原后: ${final.code === 0 ? '全绿' : '仍然红 —— 还原没成功'}`)
if (final.code !== 0) allGood = false

console.log(allGood ? '\n全部自证通过。' : '\n有变异没有变红 —— 守卫无效。')
process.exit(allGood ? 0 : 1)
