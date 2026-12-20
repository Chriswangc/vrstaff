/**
 * ============================================================
 * breakpoints.test.ts — 窄屏断点刻度纪律 (PRD F-13-e)
 * ============================================================
 *
 * ⭐ 守的是什么:
 *   2026-11-19 批次 UX-v4 之前, 全站的宽度断点是**散的**:
 *     · 办公室 760px · 主管/名册/观测 640px · 外壳 1100px
 *   ⇒ 而产品侧判定"是不是窄屏"用的是 JS 里的 `NARROW_BREAKPOINT = 768`
 *     (`src/hooks/useNarrowViewport.ts`)。
 *   ⇒ 于是 641~768px 这一段: **JS 已按窄屏把左栏收成覆盖层, CSS 还按宽屏排版**
 *     ⇒ 两套形态半屏重叠 (左栏浮在画布上, 画布仍是宽屏版式)。
 *
 * ⭐⇒ 现在全站刻度统一为 **1350 / 900 / 768 / 480** (2026-12-21 DocCRM 对齐):
 *   · 1350 紧凑桌面 (页面留白 28 → 24) · 900 平板 (留白 → 16, 多列降档);
 *   · 768 与 JS 的 NARROW_BREAKPOINT 同值 ⇒ CSS 与 JS 同一档 (抽屉导航);
 *   · 480 是超窄档 (375px 手机);
 *   · 每个**画布样式文件**都必须有 ≤768 与 ≤480 两档
 *     (「覆盖全部画布」= 逐文件可核对, 不是靠人记得)。
 *
 * ⭐⭐ 反向自检: 判据本身失明时必须报错 (见「提取器自检」那一条)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const STYLES = join(__dirname, '..', 'src', 'styles')

function allFiles(dir: string, exts: string[]): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...allFiles(full, exts))
    else if (exts.some((e) => entry.endsWith(e))) out.push(full)
  }
  return out
}

const CSS_FILES = allFiles(STYLES, ['.css'])

/** 允许的宽度断点刻度 (px)。prefers-reduced-motion 不算宽度断点。 */
const ALLOWED_WIDTH_BREAKPOINTS = [1350, 900, 768, 480]

/** 抽出文件里用到的所有 `max-width: Npx` 断点值。 */
function widthBreakpoints(css: string): number[] {
  const out = new Set<number>()
  const re = /@media[^{]*?max-width:\s*(\d+)px/g
  let m: RegExpExecArray | null
  while ((m = re.exec(css)) !== null) out.add(Number(m[1]))
  return [...out].sort((a, b) => b - a)
}

describe('PRD F-13-e · 窄屏断点刻度', () => {
  it('⭐⭐⭐ 全站只允许 1350 / 900 / 768 / 480 四档宽度断点', () => {
    const bad: string[] = []
    for (const file of CSS_FILES) {
      const css = readFileSync(file, 'utf-8')
      for (const bp of widthBreakpoints(css)) {
        if (!ALLOWED_WIDTH_BREAKPOINTS.includes(bp)) {
          bad.push(`${file.replace(STYLES, 'styles')}: ${bp}px`)
        }
      }
    }
    expect(
      bad,
      `样式层出现了刻度外的断点:\n  - ${bad.join('\n  - ')}\n`
        + '  ⇒ 断点散了 ⇒ 同一段宽度区间会出现"JS 一种形态、CSS 另一种形态"。\n'
        + `  ⇒ 允许的刻度: ${ALLOWED_WIDTH_BREAKPOINTS.join(' / ')} px`,
    ).toEqual([])
  })

  it('⭐⭐⭐ 每个画布样式文件都有 ≤768 与 ≤480 两档', () => {
    const missing: string[] = []
    for (const file of CSS_FILES) {
      // ⚠️ tokens.css **排除**: 它是 token 真相源, 自己不排版 ⇒ 不需要断点;
      //   而且 :root 里的媒体查询会被 gen-tokens.mjs 读成"token 的最后一个值"
      //   ⇒ 生成物与基线值对不上 (tokensGenSync 会红) ⇒ 它**必须**没有断点。
      if (file.endsWith('tokens.css')) continue
      const css = readFileSync(file, 'utf-8')
      const bps = widthBreakpoints(css)
      if (!bps.includes(768)) missing.push(`${file.replace(STYLES, 'styles')}: 缺 768px 档`)
      if (!bps.includes(480)) missing.push(`${file.replace(STYLES, 'styles')}: 缺 480px 档`)
    }
    expect(
      missing,
      `这些样式文件没有覆盖窄屏两档:\n  - ${missing.join('\n  - ')}\n`
        + '  ⇒ 断点补齐的口径是「逐文件可核对」, 不是靠人记得。',
    ).toEqual([])
  })

  it('⭐⭐ tokens.css 里**不许**出现宽度断点 (会破坏 token 生成管线)', () => {
    const tokens = readFileSync(join(STYLES, 'tokens.css'), 'utf-8')
    expect(
      widthBreakpoints(tokens),
      'tokens.css 里有媒体查询 ⇒ gen-tokens.mjs 会把它读成"token 的最后一个值"',
    ).toEqual([])
  })

  it('⭐⭐ 768 与产品侧 JS 的 NARROW_BREAKPOINT 同值', () => {
    const hook = readFileSync(
      join(__dirname, '..', 'src', 'hooks', 'useNarrowViewport.ts'),
      'utf-8',
    )
    const m = hook.match(/NARROW_BREAKPOINT\s*=\s*(\d+)/)
    expect(m, 'useNarrowViewport.ts 里找不到 NARROW_BREAKPOINT ⇒ 判据失明').toBeTruthy()
    expect(Number(m![1]), 'CSS 的 768px 档必须与 JS 的窄屏判定同值').toBe(768)  })

  it('⭐⭐ 反向自检: 断点提取器看得见已知的断点, 看不见不存在的', () => {
    const sample = '@media (max-width: 768px) { .a { color: red; } }\n@media (prefers-reduced-motion: reduce) { .b { color: blue; } }'
    expect(widthBreakpoints(sample)).toEqual([768])
    expect(widthBreakpoints('@media (min-width: 900px) { .a { color: red; } }')).toEqual([])
  })
})
