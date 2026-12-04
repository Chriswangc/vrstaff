/**
 * ============================================================
 * uxv6ReducedMotionGuard.test.ts — 声明了动画的规则, 必须能在
 * prefers-reduced-motion 块里找到**同选择器**的关停
 * ============================================================
 *
 * 守的性质 (2026-11-21 批次 UX-v6 · C 组收口补充):
 *   "动效要尊重 prefers-reduced-motion" —— 这一族的失败模式是**静默**的:
 *   动画照跑, 界面照常, 没有任何东西会报错; 但对前庭功能敏感的用户,
 *   一屏循环的入场/脉动就是一次真实的伤害。
 *
 * ⭐⭐ 为什么必须**按规则选择器**匹配, 不能按"类名字符串出现过就算过关":
 *   · 样式层里带动画的规则, 有一批是**第三方类名** (.ant-x-welcome /
 *     .ant-avatar) —— 它们也带入场动画, 也必须被关停;
 *   · 用 `CSS_BLOB.includes('.ant-x-welcome')` 判 ⇒ 任何**注释**或
 *     **别的规则**里提到过这个名字就算过关 ⇒ 守卫失明;
 *   ⇒ 本守卫把两侧都解析成**选择器集合**, 再做集合差。
 *
 * ⭐⭐ 判据的三条:
 *   ① 样式层里每条带 `animation` / `animation-name` 声明的规则, 它的
 *      选择器必须出现在某个 `prefers-reduced-motion` 块里;
 *   ② 那条关停规则必须真的把动画关掉 (`animation: none` / `animation-name: none`);
 *   ③ 关停规则必须给出**静态终态** (opacity / transform 等) ——
 *      只写 `animation: none` 会把元素留在动画的**第一帧** (例如
 *      rise-in 的第一帧是 opacity: 0 ⇒ 元素直接消失)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const STYLES = join(SRC, 'styles')

function cssFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) out.push(...cssFiles(p))
    else if (name.endsWith('.css')) out.push(p)
  }
  return out
}

/** 剥注释 (注释里的选择器不是规则)。 */
function stripComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
}

/** 选择器归一化: 空白折叠 + 去尾逗号。 */
function norm(sel: string): string {
  return sel.replace(/\s+/g, ' ').trim().replace(/,$/, '')
}

interface AnimationRule {
  file: string
  line: number
  selectors: string[]
  decl: string
}

/**
 * 取出一个 CSS 文本里**所有**规则 (含嵌套在 @media 里的)。
 * @returns [{ selector, body, line }]
 */
function rulesOf(css: string): { selector: string; body: string; line: number }[] {
  const out: { selector: string; body: string; line: number }[] = []
  // 逐字符扫描, 维护大括号深度, 只取**最外层**规则体 (嵌套块单独再扫)
  const re = /([^{}]+)\{([^{}]*)\}/g
  let m: RegExpExecArray | null
  while ((m = re.exec(css)) !== null) {
    // ⚠️ 选择器是**整段** m[1] (可能跨行, 例如
    //   ".stagger-in,\n.status-dot-live,\n…" 这种列表) ——
    //   只取最后一行会把整张列表丢掉 (2026-11-21 实测: 守卫把 5 个已关停的
    //   类误报成"没关停")。
    const selector = norm(m[1])
    const line = css.slice(0, m.index).split('\n').length
    out.push({ selector, body: m[2], line })
  }
  return out
}

/** 把选择器串拆成单个选择器 (逗号分隔)。 */
function splitSelectors(sel: string): string[] {
  return sel
    .split(',')
    .map((s) => norm(s))
    .filter((s) => s && !s.startsWith('@'))
}

/** 样式层里所有"带动画声明"的规则。 */
function animationRules(): AnimationRule[] {
  const out: AnimationRule[] = []
  for (const abs of cssFiles(STYLES)) {
    const rel = relative(STYLES, abs).replace(/\\/g, '/')
    const css = stripComments(readFileSync(abs, 'utf8'))
    for (const r of rulesOf(css)) {
      const m = /(?:^|;)\s*(animation|animation-name)\s*:\s*([^;]+)/.exec(r.body)
      if (!m) continue
      out.push({ file: rel, line: r.line, selectors: splitSelectors(r.selector), decl: m[2].trim() })
    }
  }
  return out
}

/**
 * 所有 prefers-reduced-motion 块里的规则 (选择器 → 规则体**列表**)。
 *
 * ⭐⭐ 为什么是**列表**不是单条:
 *   同一个选择器在 reduced-motion 块里可能出现**多条**规则 ——
 *   一条写 `animation: none !important`, 另一条写静态终态 `opacity: 1`
 *   (这正是本仓现有的写法)。只留最后一条 ⇒ "有没有关停"这条判据会被
 *   静态终态那条盖掉 ⇒ 守卫失明。
 */
function reducedMotionRules(): Map<string, { body: string; file: string; line: number }[]> {
  const map = new Map<string, { body: string; file: string; line: number }[]>()
  for (const abs of cssFiles(STYLES)) {
    const rel = relative(STYLES, abs).replace(/\\/g, '/')
    const css = stripComments(readFileSync(abs, 'utf8'))
    const blockRe = /@media\s*\(prefers-reduced-motion\s*:\s*reduce\)\s*\{/g
    let bm: RegExpExecArray | null
    while ((bm = blockRe.exec(css)) !== null) {
      // 取这个 @media 块的**内容** (按大括号配对)
      const open = css.indexOf('{', bm.index)
      let depth = 0
      let end = -1
      for (let i = open; i < css.length; i += 1) {
        if (css[i] === '{') depth += 1
        else if (css[i] === '}') {
          depth -= 1
          if (depth === 0) { end = i; break }
        }
      }
      if (end < 0) continue
      const inner = css.slice(open + 1, end)
      for (const r of rulesOf(inner)) {
        const line = css.slice(0, open + 1 + r.line).split('\n').length
        for (const sel of splitSelectors(r.selector)) {
          if (!map.has(sel)) map.set(sel, [])
          map.get(sel)!.push({ body: r.body, file: rel, line })
        }
      }
    }
  }
  return map
}

const ANIMATIONS = animationRules()
const REDUCED = reducedMotionRules()

describe('⭐⭐⭐ 动效必须尊重 prefers-reduced-motion (UX-v6 C 组收口补充)', () => {
  it('扫描器本身有效: 它看得见带动画的规则, 也看得见 reduced-motion 块', () => {
    expect(ANIMATIONS.length, '一个带 animation 声明的规则都没扫到 —— 判据失明').toBeGreaterThan(3)
    expect(REDUCED.size, '一个 prefers-reduced-motion 规则都没扫到 —— 判据失明').toBeGreaterThan(3)
    // 自检: 已知的三个缺口类确实带动画
    const known = ANIMATIONS.flatMap((a) => a.selectors)
    expect(known, '没扫到 .ant-x-welcome 的入场动画').toContain('.ant-x-welcome')
    expect(known, '没扫到 .sources-panel 的入场动画').toContain('.sources-panel')
    expect(known, '没扫到 .fe-animation 的运行时动画').toContain('.fe-animation')
  })

  it('⭐⭐⭐ 每条带动画的规则, 都要在 reduced-motion 块里有**同选择器**的关停', () => {
    const missing: string[] = []
    for (const a of ANIMATIONS) {
      for (const sel of a.selectors) {
        if (!REDUCED.has(sel)) {
          missing.push(`${a.file}:${a.line}  ${sel}  { animation: ${a.decl}; }`)
        }
      }
    }
    expect(
      missing,
      `这些规则声明了动画, 但 prefers-reduced-motion 块里**没有同选择器**的关停:\n  `
        + missing.join('\n  ')
        + '\n  ⇒ 前庭功能敏感的用户会看到满屏动效。\n'
        + '  ⇒ 修法: 在 tokens.css 的 prefers-reduced-motion 块里补同选择器的关停。',
    ).toEqual([])
  })

  it('⭐⭐ 关停规则必须真的把动画关掉 (animation: none / animation-name: none)', () => {
    const bad: string[] = []
    for (const a of ANIMATIONS) {
      for (const sel of a.selectors) {
        const rs = REDUCED.get(sel)
        if (!rs) continue
        const bodies = rs.map((r) => r.body).join('\n')
        if (!/(animation|animation-name)\s*:\s*(none|initial)\b/.test(bodies)) {
          bad.push(`${sel}  (${rs[0].file}:${rs[0].line})  关停规则里没有 animation: none`)
        }
      }
    }
    expect(bad, `这些关停规则没有真的关停动画:\n  ${bad.join('\n  ')}`).toEqual([])
  })

  it('⭐ 关停必须给出**静态终态** (只写 animation: none 会把元素留在第一帧)', () => {
    // rise-in 的第一帧是 opacity: 0 ⇒ 只关动画会让它整块消失
    const needStatic = ['.ant-x-welcome', '.sources-panel', '.fe-animation']
    const bad: string[] = []
    for (const sel of needStatic) {
      const rs = REDUCED.get(sel)
      if (!rs) continue
      const bodies = rs.map((r) => r.body).join('\n')
      if (!/(opacity|transform)\s*:/.test(bodies)) {
        bad.push(`${sel}  关停规则里没有静态终态 (opacity / transform)`)
      }
    }
    expect(bad, `这些关停缺静态终态:\n  ${bad.join('\n  ')}`).toEqual([])
  })
})
