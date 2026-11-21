#!/usr/bin/env node
/**
 * fe-ux-v6-probe-style-objects.mjs — 验证 tests/uxv6StyleObjectGuard.test.ts 真的能红。
 *
 * ⭐ 纪律: 守卫「全绿」不等于「守住了东西」。
 *   本守卫守的是"模块级样式对象不许再长回来" ——
 *   如果它只是"扫了一遍没报错", 那它可能扫的是空集合 (假绿)。
 *   ⇒ 每个判据都要自己证明: 把违规写回去, 它就红。
 *
 * 用法: node scripts/dev/fe-ux-v6-probe-style-objects.mjs
 * 退出码: 0 = 全部变异都打红且还原后全绿; 1 = 有变异没打红 (守卫无效)
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'

const TEST = 'tests/uxv6StyleObjectGuard.test.ts'

const CQP = resolve(process.cwd(), 'src/components/CitationQualityPanel.tsx')
const TP = resolve(process.cwd(), 'src/components/ThinkingProcess.tsx')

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

/** 每个变异: [名字, 文件, 从, 到, 期望输出里出现的关键词] */
const MUTATIONS = [
  {
    name: '把 map 形态的模块级样式对象写回组件 (style={styles.xxx})',
    file: CQP,
    from: '<div className="cqp-metric-label">引用合规率</div>',
    to: `<div style={styles.metricLabel}>引用合规率</div>`,
    expect: /styles\.xxx|模块级样式对象|map 形态/,
    // 同时要补回 styles 对象声明, 否则 TS 编译不过 (vitest 也会报错 —— 那也算红, 但不是我们要的判据)
    extra: [
      {
        file: CQP,
        from: 'export default function CitationQualityPanel() {',
        to: `const styles: Record<string, React.CSSProperties> = {
  metricLabel: { fontSize: 'var(--text-xs)' },
}

export default function CitationQualityPanel() {`,
      },
    ],
  },
  {
    name: '把 flat 形态的模块级样式对象写回组件 (style={xxxStyle})',
    file: TP,
    from: '<div className="tp-prob-row">',
    to: '<div style={probRowStyle}>',
    expect: /模块级样式对象|flat|xxxStyle/,
    extra: [
      {
        file: TP,
        from: '// ============================================================\n// 通用样式',
        to: `const probRowStyle: React.CSSProperties = {
  display: 'flex',
}

// ============================================================
// 通用样式`,
      },
    ],
  },
  {
    name: '新增一处未登记的局部合并对象 (豁免在悄悄扩大)',
    file: TP,
    from: '<div className="tp-detail-row">',
    to: '<div style={mergedLocal}>',
    expect: /豁免|局部合并/,
    extra: [
      {
        file: TP,
        from: '// ============================================================\n// 通用样式',
        to: `function useLocal() {
  const mergedLocal = { display: 'flex' }
  return mergedLocal
}

// ============================================================
// 通用样式`,
      },
    ],
  },
  {
    name: '把内联站点数顶过 60 的预算线',
    file: CQP,
    from: '<div className="cqp-note">',
    to: `<div style={{ color: 'red' }}><span style={{ color: 'blue' }} /><i style={{ color: 'green' }} /></div>`,
    expect: /上限 60|预算|站点/,
    extra: [],
  },
]

const originals = new Map()
for (const m of MUTATIONS) {
  for (const f of [m.file, ...m.extra.map((e) => e.file)]) {
    if (!originals.has(f)) originals.set(f, readFileSync(f, 'utf8'))
  }
}

let allGood = true

const base = runTest()
console.log(`${base.code === 0 ? '✅' : '❌'} 基线 (未变异): ${base.code === 0 ? '全绿' : '就是红的 —— 先修基线'}`)
if (base.code !== 0) {
  console.log(base.out.split('\n').slice(-40).join('\n'))
  allGood = false
}

for (const m of MUTATIONS) {
  const files = [m.file, ...m.extra.map((e) => e.file)]
  let ok = true
  for (const f of files) {
    const original = originals.get(f)
    let mutated = original.replace(m.from, m.to)
    if (mutated === original) {
      console.log(`❌ 变异「${m.name}」的主锚点没匹配上 —— 先修锚点`)
      ok = false
      break
    }
    for (const e of m.extra) {
      if (e.file !== f) continue
      const before = mutated
      mutated = mutated.replace(e.from, e.to)
      if (mutated === before) {
        console.log(`❌ 变异「${m.name}」的辅助锚点没匹配上 —— 先修锚点`)
        ok = false
        break
      }
    }
    if (!ok) break
    writeFileSync(f, mutated, 'utf8')
  }
  if (!ok) {
    allGood = false
    continue
  }
  try {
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
    for (const f of files) writeFileSync(f, originals.get(f), 'utf8')
  }
}

const final = runTest()
console.log(`${final.code === 0 ? '✅' : '❌'} 还原后: ${final.code === 0 ? '全绿' : '仍然红 —— 还原没成功'}`)
if (final.code !== 0) allGood = false

console.log(allGood ? '\n全部自证通过。' : '\n有变异没有变红 —— 守卫无效。')
process.exit(allGood ? 0 : 1)
