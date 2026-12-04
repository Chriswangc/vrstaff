/**
 * ============================================================
 * uxv6StyleLiteralGuard.test.ts — 样式层不许留**行高 / 时长 / 字号字面量**
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v6 · C 组):
 *   "刻度只有一个出处" —— 这一族的失败模式是**慢慢长回来**:
 *   今天样式层里 21 处 `line-height: 1.6` 全走 token,
 *   明天有人写新规则时顺手敲一个 `line-height: 1.5`, 刻度就多了一个出处;
 *   再有人写 `animation: breathe 2.4s`, 动效刻度也断了 ——
 *   **没有任何东西会报错**, 只是两种写法开始共存, 改刻度时漏改一半。
 *
 * ⭐ 三条口径:
 *   ① **行高**: 样式层的每一处 `line-height` 都必须走 `--leading-*` token。
 *      (正文 1.5 / 标题 1.3 —— TEAM.md §3-2)
 *   ② **时长**: `animation` / `transition` 家族里不许出现秒/毫秒字面量。
 *   ③ **字号**: `font-size` 不许出现 px 字面量 (相对单位 em/rem 允许 ——
 *      相对单位的含义是"跟着上下文缩放", 不是刻度值)。
 *
 * ⭐⭐ 为什么把 tokens.css 的 :root 块排除掉:
 *   token 的**定义**本来就住在那里 (`--motion-fast: 150ms`) ——
 *   那是刻度的**出处**, 不是"绕过刻度的写法"。
 *   ⇒ 只扫 :root 之外的声明。
 *
 * ⭐⭐ 为什么注释要剥:
 *   本仓库的纪律是"凡是判断都写进注释" ⇒ 注释里出现
 *   `line-height: 1.3` (说明它已被改走 token) 是正常写法。
 *
 * ⭐⭐ 时长的**两套刻度** (2026-11-20 UX-v6 C 组的技术裁定):
 *   · `--motion-fast/base/slow` = 150 / 200 / 250ms —— 管**状态过渡**
 *     (一次性的, 越短越利落);
 *   · `--loop-*` = 1.1s ~ 2.6s —— 管**环境循环** (骨架微光 / 呼吸点 /
 *     办公室场景 / 链路脉动)。它们是**常驻**的: 2.6s 的蒸汽升腾压到 250ms
 *     就是每秒 4 轮 ⇒ 满屏频闪 (可读性 + 视觉疲劳)。
 *   ⇒ 两条刻度各管一段, 样式层零字面量; 本守卫把这条分工也钉住
 *     (见"动效刻度分工"那组用例)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const STYLES = join(__dirname, '..', 'src', 'styles')
const TOKENS_CSS = join(STYLES, 'tokens.css')

function cssFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) out.push(...cssFiles(p))
    else if (name.endsWith('.css')) out.push(p)
  }
  return out
}

const FILES = cssFiles(STYLES)

/** 剥注释 —— 注释里的字面量不是声明。 */
function stripComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/**
 * 去掉 tokens.css 的 :root 块 —— token 的**定义**住在那里,
 * 它是刻度的出处, 不是"绕过刻度的写法"。
 */
function withoutRootBlock(css: string): string {
  return css.replace(/:root\s*\{[^{}]*\}/g, ':root{/* tokens */}')
}

interface Offender {
  file: string
  line: number
  text: string
  rule: string
}

/**
 * 扫一处样式表, 找出所有"字面量"违规。
 * @param file 相对 styles/ 的路径 (用于报错)
 */
export function scanStyleLiterals(file: string, css: string): Offender[] {
  const out: Offender[] = []
  const text = file === 'tokens.css' ? withoutRootBlock(stripComments(css)) : stripComments(css)
  const lines = text.split(/\r?\n/)
  const lineOf = (index: number): number => text.slice(0, index).split('\n').length

  const push = (index: number, rule: string, snippet: string) => {
    out.push({ file, line: lineOf(index), text: snippet.trim(), rule })
  }

  // ① 行高: 必须是 var(--leading-*)
  const lh = /line-height\s*:\s*([^;}]+)/g
  let m: RegExpExecArray | null
  while ((m = lh.exec(text)) !== null) {
    const value = m[1].trim()
    if (!/^var\(--leading-[a-z0-9-]+\)$/.test(value)) {
      push(m.index, 'line-height', `line-height: ${value}`)
    }
  }

  // ② 时长: animation / transition 家族里不许有秒毫秒字面量
  const dur = /(?:^|[;{\s])(animation|animation-delay|animation-duration|transition|transition-delay|transition-duration)\s*:\s*([^;}]+)/g
  while ((m = dur.exec(text)) !== null) {
    const value = m[2].trim()
    const hit = value.match(/\d*\.?\d+(?:ms|s)\b/)
    if (hit) push(m.index, `${m[1]} 时长`, `${m[1]}: ${value}`)
  }

  // ③ 字号: px 字面量 (em / rem / % 是相对单位, 允许)
  const fs = /font-size\s*:\s*([^;}]+)/g
  while ((m = fs.exec(text)) !== null) {
    const value = m[1].trim()
    if (/\d*\.?\d+px\b/.test(value)) push(m.index, 'font-size', `font-size: ${value}`)
  }

  void lines
  return out
}

/** 全样式层的违规清单。 */
function allOffenders(): Offender[] {
  const out: Offender[] = []
  for (const abs of FILES) {
    const rel = relative(STYLES, abs).replace(/\\/g, '/')
    out.push(...scanStyleLiterals(rel, readFileSync(abs, 'utf8')))
  }
  return out
}

const TOKENS_CSS_TEXT = readFileSync(TOKENS_CSS, 'utf8')
const ROOT_BLOCK = (() => {
  const m = stripComments(TOKENS_CSS_TEXT).match(/:root\s*\{([^{}]*)\}/)
  if (!m) throw new Error('tokens.css 没有 :root 块')
  return m[1]
})()

function token(name: string): string {
  const m = ROOT_BLOCK.match(new RegExp(`--${name}:\\s*([^;]+);`))
  if (!m) throw new Error(`tokens.css 没有 --${name}`)
  return m[1].trim()
}

describe('⭐⭐ 样式层不许留行高 / 时长 / 字号字面量 (UX-v6 C 组)', () => {
  it('扫描器本身有效: 它看得见行高、时长、字号三种字面量', () => {
    const sample = `
      .a { line-height: 1.6; }
      .b { animation: breathe 2.4s ease infinite; }
      .c { font-size: 13px; }
    `
    const found = scanStyleLiterals('sample.css', sample)
    const rules = found.map((f) => f.rule)
    // ⚠️ 不比较排序后的数组: 规则名里有中文, 排序受 locale 影响 ⇒ 用集合比。
    expect(new Set(rules)).toEqual(new Set(['line-height', 'animation 时长', 'font-size']))
  })

  it('扫描器本身有效: token 化的写法**不**算违规', () => {
    const sample = `
      .a { line-height: var(--leading-body); }
      .b { animation: breathe var(--loop-breathe) ease infinite; }
      .c { font-size: var(--text-xs); }
      .d { font-size: 0.875em; }
    `
    expect(scanStyleLiterals('sample.css', sample)).toEqual([])
  })

  it('⭐⭐⭐ 样式层零行高 / 时长 / 字号字面量', () => {
    const offenders = allOffenders()
    expect(
      offenders,
      `样式层还有 ${offenders.length} 处字面量 ⇒ 刻度被绕开了:\n`
        + offenders.map((o) => `  ${o.file}:${o.line}  [${o.rule}]  ${o.text}`).join('\n')
        + '\n  ⇒ 行高走 var(--leading-body) / var(--leading-display);'
        + '\n  ⇒ 时长走 var(--motion-*) / var(--loop-*) / var(--stagger-step) / var(--flow-step);'
        + '\n  ⇒ 字号走 var(--text-*)。',
    ).toEqual([])
  })

  it('⭐ tokens.css 的 :root 块里**确实**有刻度 (扫描范围没把出处也扫掉)', () => {
    // 自检: 守卫不能因为"扫不到东西"而假绿 —— :root 里的 token 定义必须还在。
    expect(token('motion-fast')).toBe('150ms')
    expect(token('motion-base')).toBe('200ms')
    expect(token('motion-slow')).toBe('250ms')
    expect(token('leading-body')).toBe('1.5')
    expect(token('leading-display')).toBe('1.3')
  })
})

describe('⭐⭐ 动效刻度分工 (过渡 150–250ms / 环境循环另走 --loop-*)', () => {
  it('⭐⭐ 过渡动效只许引用 --motion-* (不许拿循环周期做过渡)', () => {
    const offenders: string[] = []
    for (const abs of FILES) {
      const rel = relative(STYLES, abs).replace(/\\/g, '/')
      const text = stripComments(readFileSync(abs, 'utf8'))
      const re = /(?:^|[;{\s])(transition|transition-delay|transition-duration)\s*:\s*([^;}]+)/g
      let m: RegExpExecArray | null
      while ((m = re.exec(text)) !== null) {
        const value = m[2].trim()
        if (/var\(--loop-/.test(value)) {
          offenders.push(`${rel}: ${m[1]}: ${value}`)
        }
      }
    }
    expect(
      offenders,
      `过渡里用了循环周期 ⇒ 状态过渡会变成"慢半拍":\n  ${offenders.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐ 循环动画的周期都 ≥ 1s (压到 250ms = 每秒 4 轮 = 频闪)', () => {
    const loops = [...ROOT_BLOCK.matchAll(/--loop-([a-z0-9-]+)\s*:\s*([0-9.]+)s\s*;/g)]
    expect(loops.length, '一个 --loop-* token 都没找到 —— 判据失效了(守卫会假绿)').toBeGreaterThan(0)
    const tooFast = loops
      .filter(([, , value]) => Number(value) < 1)
      .map(([name, , value]) => `--loop-${name}: ${value}`)
    expect(
      tooFast,
      `循环周期被压到 1s 以下 ⇒ 变成频闪:\n  ${tooFast.join('\n  ')}`,
    ).toEqual([])
  })
})
