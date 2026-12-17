/**
 * ============================================================
 * uxv6StyleObjectGuard.test.ts — 模块级样式对象不许再长回来
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v6 · P2 / A 组):
 *   "界面的样式住在**样式层**" —— 这一族的失败模式是**慢慢长回来**:
 *   今天组件里一个样式对象都没有, 明天有人写
 *   `const styles = { card: { padding: 8 } }`, 后天又来一个 ——
 *   每一次都"只加几行", 没人觉得它在长胖。
 *
 * ⭐ 三条口径:
 *   ① `.tsx` 真实站点的 `style={` 站点数 ≤ 60
 *      (基线 177 ⇒ UX-v5 降到 1 处字面量; UX-v6 P2 把 114 处模块级对象搬走
 *       ⇒ 本批实测 59)
 *   ② **模块级样式对象引用 = 0**:
 *      · map 形态  `style={styles.xxx}`      —— 组件里的 `const styles = {...}`
 *      · flat 形态 `style={xxxStyle}`         —— 组件里的 `const xxxStyle = {...}`
 *      两种都必须是 0 —— 声明只能住在样式层。
 *   ③ **局部合并对象** (`style={merged}`) 是**登记过的**豁免:
 *      CodePane / SemanticTag 两处 (S6 删 StatusDot 后少一处), 它们的静态那半**已经**在
 *      样式层 (UX-v5 收编), 剩下的 style prop 是"调用方透传 + 运行时值"。
 *      ⇒ 豁免是**具名**的: 新增一处必须先进这张表 (守卫会红), 不能悄悄长出来。
 *
 * ⭐ 怎么判定"模块级":
 *   模块级对象声明写在**行首** (缩进 0); 函数内部的局部对象是缩进的。
 *   ⇒ 只认行首的 `const <name> ... = {`。
 *
 * ⭐ 为什么不复用 inlineStyleBudget 的扫描器:
 *   那条守的是"内联样式**字面量**的条数与归属";
 *   本条守的是"**模块级样式对象**有没有复活" —— 两件事, 两个判据。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = join(__dirname, '..', 'src')

/** PRD F-13-a 的验收线 (与 inlineStyleBudget 同源)。 */
const MAX_INLINE_SITE = 60

/**
 * 登记豁免: 局部合并对象 `style={merged}` 的登记站点。
 * key = `文件相对 src/的路径:行号`, value = 理由。
 * ⭐ S6: `components/StatusDot.tsx` 无人引用已删 ⇒ 它的登记一并删掉
 *   (守卫会红在「登记过的豁免站点不见了」⇒ 删对了)。
 */
const REGISTERED_LOCAL_MERGES: Record<string, string> = {
  'components/CodePane.tsx:42':
    'CodePane 的 style prop 是**调用方透传** (外部要临时加一条样式); 静态那半已在样式层 (.fe-code-max-h / .code-block-*), 运行时那半是 --fe-max-height',
  'components/SemanticTag.tsx:80':
    'SemanticTag 的 style prop 同上 (调用方透传); 静态那半已在样式层 (.fe-semantic / .fe-semantic-dot), 运行时那半是 --fe-tone / --fe-tint (2026-12-09 批次 3 加 variant 后行号 66 → 80)',
}

function walk(dir: string, exts: string[], out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, exts, out)
    else if (exts.some((e) => name.endsWith(e))) out.push(p)
  }
  return out
}

const TSX_FILES = walk(SRC, ['.tsx'])

interface Site {
  file: string
  line: number
  expr: string
  kind: 'cssVars' | 'moduleObject' | 'mapObject' | 'localObject' | 'inlineLiteral' | 'other'
}

const SITES: Site[] = []

for (const abs of TSX_FILES) {
  const text = readFileSync(abs, 'utf8')
  const rel = relative(SRC, abs).replace(/\\/g, '/')
  const lines = text.split(/\r?\n/)

  /** 行首 (缩进 0) 的模块级 const 对象名。 */
  const moduleObjects = new Set<string>()
  for (const m of text.matchAll(/^const\s+([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=\s*\{/gm)) {
    moduleObjects.add(m[1])
  }

  for (const m of text.matchAll(/style=\{([^}]*)\}/g)) {
    const line = text.slice(0, m.index).split('\n').length
    const expr = m[1].trim()
    let kind: Site['kind'] = 'other'
    if (/^cssVars\(/.test(expr)) kind = 'cssVars'
    else if (/^styles\./.test(expr)) kind = 'mapObject'
    else if (/^[A-Za-z_$][\w$]*$/.test(expr)) {
      kind = moduleObjects.has(expr) ? 'moduleObject' : 'localObject'
    } else if (expr.startsWith('{')) kind = 'inlineLiteral'
    SITES.push({ file: rel, line, expr: expr.slice(0, 90), kind })
  }
  void lines
}

const keyOf = (s: Site) => `${s.file}:${s.line}`

describe('⭐⭐ 模块级样式对象不许再长回来 (UX-v6 P2 / A 组)', () => {
  it('扫描器本身有效: 它认得出模块级对象 / map 形态 / cssVars 三种站点', () => {
    const counts = { module: 0, map: 0, cssVars: 0 }
    for (const s of SITES) {
      if (s.kind === 'moduleObject') counts.module += 1
      if (s.kind === 'mapObject') counts.map += 1
      if (s.kind === 'cssVars') counts.cssVars += 1
    }
    // 搬迁之后: map 形态 0 · 模块级 0 · cssVars 仍全量保留
    expect(counts.map, '还有 style={styles.xxx} 的站点').toBe(0)
    expect(counts.module, '还有 style={xxxStyle} 的站点').toBe(0)
    // ⭐ S5: 虚拟办公室 / 旧 AO 本体等模块整体退役 ⇒ 站点数合法下降 (原 >40)。
    //   下限只防「被搬成静态」, 不再是旧 IA 的量。
    expect(counts.cssVars, 'cssVars 站点一个都不剩 —— 运行时值被搬成静态了?').toBeGreaterThan(20)
  })

  it('⭐⭐⭐ `.tsx` 真实站点的 style={ 站点数 ≤ 60 (基线 177)', () => {
    expect(
      SITES.length,
      `内联样式站点现在有 ${SITES.length} 处 (上限 ${MAX_INLINE_SITE}, 基线 177):\n`
        + SITES.map((s) => `  ${keyOf(s)}  [${s.kind}]  ${s.expr}`).join('\n'),
    ).toBeLessThanOrEqual(MAX_INLINE_SITE)
  })

  it('⭐⭐⭐ 模块级样式对象引用 = 0 (声明只能住在样式层)', () => {
    const bad = SITES.filter((s) => s.kind === 'moduleObject' || s.kind === 'mapObject')
    expect(
      bad,
      `这些站点又在引用组件里的样式对象 ⇒ 声明跑回组件里了:\n`
        + bad.map((s) => `  ${keyOf(s)}  ${s.expr}`).join('\n'),
    ).toEqual([])
  })

  it('⭐⭐ 局部合并对象只有登记过的那几处 (豁免必须具名)', () => {
    const locals = SITES.filter((s) => s.kind === 'localObject')
    const found = new Set(locals.map(keyOf))
    const missing = Object.keys(REGISTERED_LOCAL_MERGES).filter((k) => !found.has(k))
    const extra = [...found].filter((k) => !REGISTERED_LOCAL_MERGES[k])
    expect(
      missing,
      `登记过的豁免站点不见了(行号漂移?):\n  ${missing.join('\n  ')}\n`
        + '  ⇒ 豁免失效 = 那个站点现在没人管了, 或者它已经不需要豁免了(请删登记)。',
    ).toEqual([])
    expect(
      extra,
      `这些局部合并对象**没有登记** ⇒ 豁免在悄悄扩大:\n  ${extra.join('\n  ')}\n`
        + '  ⇒ 新增一处必须先写清理由, 再把它加进 REGISTERED_LOCAL_MERGES。',
    ).toEqual([])
  })

  it('⭐ 登记的豁免每条都要有理由 (空理由 = 无效登记)', () => {
    const empty = Object.entries(REGISTERED_LOCAL_MERGES)
      .filter(([, reason]) => !reason || reason.trim().length < 10)
      .map(([k]) => k)
    expect(empty, '这些豁免没写理由').toEqual([])
  })
})
