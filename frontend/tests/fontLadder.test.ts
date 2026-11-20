/**
 * ============================================================
 * fontLadder.test.ts — 字号阶梯 / 行高 / 动效刻度守卫
 * ============================================================
 *
 * ⭐⭐ 本文件守的是 **TEAM.md §3 前端美观第 2 条**(部门红线):
 *   「固定 12/14/16/20/24/32」「行高 1.5(正文)/1.3(标题)」
 *   「动效 150–250ms」。
 *
 * ⭐ 此前项目的阶梯是 11/12/13/14/16/20/24/28/32 —— 11px 与 13px 两档
 *   让"区块标题 13px / 卡片标题 12px / 描述 11px"只差 1–2px ⇒ **层级塌陷**
 *   (设计侧实测: 主管页 11px 中文 31 处)。本批 (2026-11-19 UX-v2) 把它
 *   收敛到部门红线, 并新增 **--text-table** (12px) 给密集表格保密度。
 *
 * ⚠️ 本文件是**样式层的**守卫; token 的**唯一出处**仍是 tokens.css,
 *   生成物 tokens.gen.ts 由 tests/tokensGenSync.test.ts 逐字比对。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'path'

const STYLES = join(__dirname, '..', 'src', 'styles')
const TOKENS_CSS = readFileSync(join(STYLES, 'tokens.css'), 'utf8')

const ROOT_BLOCK = (() => {
  const m = TOKENS_CSS.match(/:root\s*\{([^{}]*)\}/)
  if (!m) throw new Error('tokens.css 没有 :root 块')
  return m[1]
})()

function token(name: string): string {
  const m = ROOT_BLOCK.match(new RegExp(`--${name}:\\s*([^;]+);`))
  if (!m) throw new Error(`tokens.css 没有 --${name}`)
  return m[1].trim()
}

/** 递归收集 styles 下的全部 css */
function cssFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) out.push(...cssFiles(p))
    else if (name.endsWith('.css')) out.push(p)
  }
  return out
}

const ALL_CSS = cssFiles(STYLES)

describe('⭐⭐ 字号阶梯 (TEAM.md §3-2: 12/14/16/20/24/32)', () => {
  it('阶梯就是 12/14/16/20/24/32 —— 11px 与 13px 已退出', () => {
    expect(token('text-xs')).toBe('12px')
    expect(token('text-sm')).toBe('12px')
    expect(token('text-base')).toBe('14px')
    expect(token('text-md')).toBe('16px')
    expect(token('text-lg')).toBe('20px')
    expect(token('text-xl')).toBe('24px')
    expect(token('text-2xl')).toBe('32px')
    // ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-b): --text-3xl 已删 ——
    //   它与 --text-2xl 同值 (32px) 且零引用 ⇒ 阶梯里没有"第三档 32px"。
    expect(
      ROOT_BLOCK.includes('--text-3xl:'),
      'tokens.css 里不该再有 --text-3xl (与 --text-2xl 同值且零引用)',
    ).toBe(false)
  })

  it('⭐ KPI 数字 28 → 32 (并入 --text-2xl 那一档)', () => {
    expect(token('text-stat')).toBe('32px')
  })

  it('⭐⭐ 新增 --text-table (12px): 表格与正文的密度差是**故意的**', () => {
    expect(token('text-table')).toBe('12px')
    // 表格真的用它 (不是定义了一个没人消费的 token)
    expect(TOKENS_CSS).toMatch(/\.ant-table\s*\{[^}]*font-size:\s*var\(--text-table\)/)
  })

  it('⭐ 行高 = 1.5(正文) / 1.3(标题)', () => {
    expect(token('leading-body')).toBe('1.5')
    expect(token('leading-display')).toBe('1.3')
  })

  it('⭐⭐ 标题行高走 token (样式层不再有 line-height: 1.3 字面量)', () => {
    // ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-b): --leading-display 此前声明了却
    //   零引用, 样式层里散着 6 处 `line-height: 1.3` 字面量 ⇒ 刻度被绕开。
    //   现在 6 处一律改走 var(--leading-display) ⇒ 刻度只有一个出处。
    const offenders: string[] = []
    for (const file of ALL_CSS) {
      const text = readFileSync(file, 'utf8')
      text.split(/\r?\n/).forEach((line, i) => {
        if (/line-height:\s*1\.3\s*;/.test(line)) {
          offenders.push(`${file.split(/[\\/]/).pop()}:${i + 1}: ${line.trim()}`)
        }
      })
    }
    expect(
      offenders,
      `样式层还有 ${offenders.length} 处 line-height: 1.3 字面量 ⇒ 行高刻度被绕开了:\n  `
        + offenders.join('\n  '),
    ).toEqual([])
  })

  it('⭐⭐ 样式层不再有 11px / 13px 的**字号字面量** (阶梯被字面量破坏)', () => {
    const offenders: string[] = []
    for (const file of ALL_CSS) {
      const text = readFileSync(file, 'utf8')
      text.split(/\r?\n/).forEach((line, i) => {
        const m = line.match(/font-size:\s*(11|13)px/)
        if (m) offenders.push(`${file.split(/[\\/]/).pop()}:${i + 1}: ${line.trim()}`)
      })
    }
    expect(
      offenders,
      `样式层还有 ${offenders.length} 处 11px/13px 字号字面量 ⇒ 阶梯被绕开了:\n  `
        + offenders.join('\n  '),
    ).toEqual([])
  })

  it('⭐⭐ 样式层的字号字面量**一律走 token** (不许有字面量)', () => {
    const offenders: string[] = []
    for (const file of ALL_CSS) {
      const text = readFileSync(file, 'utf8')
      text.split(/\r?\n/).forEach((line, i) => {
        const m = line.match(/font-size:\s*\d+px/)
        if (m) offenders.push(`${file.split(/[\\/]/).pop()}:${i + 1}: ${line.trim()}`)
      })
    }
    expect(
      offenders,
      `样式层还有 ${offenders.length} 处字号字面量 ⇒ 字面量会绕过阶梯:\n  `
        + offenders.join('\n  '),
    ).toEqual([])
  })
})

describe('⭐⭐ 动效刻度 (TEAM.md §3-6: 150–250ms)', () => {
  it('三档动效 = 150 / 200 / 250', () => {
    expect(token('motion-fast')).toBe('150ms')
    expect(token('motion-base')).toBe('200ms')
    expect(token('motion-slow')).toBe('250ms')
  })

  it('⭐⭐ 界面**过渡**里不再有字面量时长 (循环动效不在此列)', () => {
    const offenders: string[] = []
    for (const file of ALL_CSS) {
      const text = readFileSync(file, 'utf8')
      text.split(/\r?\n/).forEach((line, i) => {
        if (!/^\s*transition:/.test(line)) return
        if (/var\(--motion-/.test(line)) return
        if (/\d*\.?\d+m?s\b/.test(line)) {
          offenders.push(`${file.split(/[\\/]/).pop()}:${i + 1}: ${line.trim()}`)
        }
      })
    }
    expect(
      offenders,
      `这些过渡还写着字面量时长 ⇒ 动效刻度被绕开了:\n  ` + offenders.join('\n  '),
    ).toEqual([])
  })
})
