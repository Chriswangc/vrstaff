/**
 * ============================================================
 * antdComponentTokens.test.ts — 组件默认长相收口 (PRD F-07)
 * ============================================================
 *
 * ⭐⭐⭐ 守的是什么 (TEAM.md §3 前端美观第 1 条「禁止框架默认长相」):
 *   2026-11-19 批次 UX-v4 之前, `theme/antdTheme.ts` 只映射了 18 种 antd 组件,
 *   而全仓实际用了 32 种 ⇒ **14 种组件带着框架默认长相出镜**
 *   (Alert / Avatar / Badge / Checkbox / Descriptions / Divider / Form /
 *    Slider / Spin / Switch / Typography / Upload …)。
 *   而且 `boxShadow / boxShadowSecondary / boxShadowTertiary` 三档**没被覆盖**
 *   ⇒ Modal / Drawer / Dropdown / Popover / Tooltip / Table 仍用 antd 默认阴影
 *   (带蓝色调的三层投影, 与本项目「冷黑低透明」的投影语言不是一回事)。
 *
 * ⭐ 三条判据:
 *   F7-a  全仓 `import { X } from 'antd'` 的 X **100%** 有 token 映射登记;
 *   F7-b  `boxShadow*` 三档被接管, 值取自本项目 `--shadow-*` token;
 *   F7-c  样式层 (src/styles) 里的 `border-radius` 值 **0 处字面量**
 *         (只允许 `var(--radius-*)` / `0` / `50%` / `100%`)。
 *
 * ⭐⭐ 为什么判据要**能报出问题**（反向自检）:
 *   「扫到 import 就要求登记」这种判据, 只要把扫描器写坏就会**永远绿**。
 *   ⇒ 下面用**自带夹具**证明: ① 提取器看得见已知的 antd 导入;
 *   ② 一个没登记的组件名必须被报出来; ③ 一个没 token 的 border-radius 必须被报出来。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

import {
  ANTD_COMPONENT_TOKEN_MAP,
  ANTD_COMPONENT_TOKEN_KEYS,
  ANTD_COMPONENTS_WITHOUT_TOKENS,
  buildThemeConfig,
} from '../src/theme/antdTheme'
import { tokens } from '../src/theme/tokens.gen'

const SRC = join(__dirname, '..', 'src')
const STYLES = join(SRC, 'styles')

function allFiles(dir: string, exts: string[]): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      out.push(...allFiles(full, exts))
    } else if (exts.some((e) => entry.endsWith(e))) {
      out.push(full)
    }
  }
  return out
}

const SOURCE_FILES = allFiles(SRC, ['.ts', '.tsx'])
const CSS_FILES = allFiles(STYLES, ['.css'])

/**
 * ⭐ 抽出一批源码里 `from 'antd'` 的**具名导入**。
 *
 * ⚠️ `import type { X } from 'antd'` 与 `import { type X } from 'antd'` 都是
 *   **类型**不是组件 ⇒ 必须排除 (否则 `UploadProps` / `BadgeProps` 会被当成组件 ⇒ 假红)。
 * ⚠️ `import { App as AntApp }` 的**原名**是 `App` ⇒ 取 `as` 左边那一段。
 * ⚠️ **必须剥注释** —— 本仓库的纪律是"凡是判断都写进注释", 注释里写着
 *   `import { X } from 'antd'` 是正常写法 ⇒ 不剥注释就假红。
 */
export function antdNamedImports(source: string): string[] {
  // 剥注释（块注释 + 行注释）
  const noComments = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  // 先剥掉整条 type-only import
  const noType = noComments.replace(/import\s+type\s+[^;]*?from\s*['"][^'"]+['"];?/g, '')
  const out: string[] = []
  const re = /import\s*\{([^}]*)\}\s*from\s*['"]antd['"]/g
  let m: RegExpExecArray | null
  while ((m = re.exec(noType)) !== null) {
    for (const raw of m[1].split(',')) {
      const part = raw.trim()
      if (!part) continue
      // ⚠️ 内联 type 修饰符: `{ Badge, type BadgeProps }` ⇒ BadgeProps 是类型
      if (/^type\s+/.test(part)) continue
      const original = part.split(/\s+as\s+/)[0].trim()
      if (original) out.push(original)
    }
  }
  return out
}

/** 全仓实际用到的 antd 组件名（去重、排序）。 */
function usedAntdComponents(): string[] {
  const all = new Set<string>()
  for (const f of SOURCE_FILES) {
    for (const name of antdNamedImports(readFileSync(f, 'utf-8'))) {
      all.add(name)
    }
  }
  return [...all].sort()
}

/** 登记在案的组件名（有 token 映射的 + 显式豁免的）。 */
function registeredComponents(): Set<string> {
  return new Set([
    ...Object.keys(ANTD_COMPONENT_TOKEN_MAP),
    ...Object.keys(ANTD_COMPONENT_TOKEN_KEYS),
    ...Object.keys(ANTD_COMPONENTS_WITHOUT_TOKENS),
  ])
}

describe('PRD F-07 · 组件默认长相收口', () => {
  it('提取器看得见已知的 antd 导入 (扫描器失明 = 守卫假绿)', () => {
    const src = `
      import { Button, Table } from 'antd'
      import { App as AntApp, type UploadProps } from 'antd'
      import type { BadgeProps } from 'antd'
      /* 注释里的 import { Ghost } from 'antd' 不算数 */
      // import { Ghost2 } from 'antd'
    `
    const found = antdNamedImports(src).sort()
    expect(found).toEqual(['App', 'Button', 'Table'])
    // ⭐ 类型导入不许混进来
    expect(found).not.toContain('UploadProps')
    expect(found).not.toContain('BadgeProps')
    // ⭐ 注释里的不许混进来
    expect(found).not.toContain('Ghost')
    expect(found).not.toContain('Ghost2')
  })

  it('⭐⭐⭐ F7-a: 全仓用到的 antd 组件 100% 有 token 映射登记', () => {
    const used = usedAntdComponents()
    const registered = registeredComponents()

    expect(used.length, '一个 antd 组件都没扫到 ⇒ 扫描器失明').toBeGreaterThan(20)

    const missing = used.filter((c) => !registered.has(c))
    expect(
      missing,
      `这些 antd 组件在 antdTheme.ts 里**没有** token 映射登记: ${missing.join(', ')}\n`
        + '  ⇒ 它们会带着**框架默认长相**出镜 (TEAM.md §3 前端美观第 1 条)。\n'
        + '  ⇒ 修法: 在 ANTD_COMPONENT_TOKEN_MAP 里给它 token; '
        + '若 antd 确实没有它的组件级 token, 登记进 ANTD_COMPONENTS_WITHOUT_TOKENS 并写清理由。',
    ).toEqual([])
  })

  it('⭐⭐ 每一条豁免登记都必须写清理由 (空理由 = 没登记)', () => {
    for (const [name, reason] of Object.entries(ANTD_COMPONENTS_WITHOUT_TOKENS)) {
      expect(reason.trim(), `${name} 的豁免理由是空的`).not.toBe('')
    }
  })

  it('⭐⭐ 每个登记在案的组件要么有**非空** token 值, 要么在豁免表里', () => {
    const exempt = new Set(Object.keys(ANTD_COMPONENTS_WITHOUT_TOKENS))
    for (const key of Object.keys(ANTD_COMPONENT_TOKEN_KEYS)) {
      const target = ANTD_COMPONENT_TOKEN_KEYS[key]
      const entry = (ANTD_COMPONENT_TOKEN_MAP as Record<string, Record<string, unknown>>)[target]
      const hasValue = !!entry && Object.keys(entry).length > 0
      const isExempt = exempt.has(target)
      expect(
        hasValue || isExempt,
        `${key} 指向的 token 键 ${target} 既没有 token 值, 也不在豁免表里`,
      ).toBe(true)
    }
  })

  it('⭐⭐⭐ F7-b: boxShadow 三档被本项目 token 接管', () => {
    const token = buildThemeConfig().token as Record<string, unknown>
    expect(token.boxShadow, 'boxShadow 没被接管 ⇒ 浮层还在用 antd 默认阴影').toBe(tokens.shadowMd)
    expect(token.boxShadowSecondary).toBe(tokens.shadowSm)
    expect(token.boxShadowTertiary).toBe(tokens.shadowXs)
  })

  it('⭐⭐ 阴影值不是 antd 默认那一套 (必须是本项目的冷黑低透明投影)', () => {
    const token = buildThemeConfig().token as Record<string, unknown>
    for (const k of ['boxShadow', 'boxShadowSecondary', 'boxShadowTertiary']) {
      const v = String(token[k])
      expect(v, `${k} 不该是 antd 默认阴影`).not.toContain('rgba(0, 0, 0')
      expect(v, `${k} 应当取自 --shadow-* token`).toMatch(/rgba\(16, 24, 40/)
    }
  })
})

describe('PRD F-07-c · border-radius 字面量清零', () => {
  /** 允许的 border-radius 取值形态。 */
  const ALLOWED_EXACT = new Set(['0', '50%', '100%'])

  function borderRadiusLiterals(css: string): string[] {
    const out: string[] = []
    const re = /border-radius\s*:\s*([^;]+);/g
    let m: RegExpExecArray | null
    while ((m = re.exec(css)) !== null) {
      const value = m[1].trim()
      if (value.includes('var(')) continue
      const parts = value.split(/\s+/).map((p) => p.trim())
      if (parts.every((p) => ALLOWED_EXACT.has(p))) continue
      out.push(value)
    }
    return out
  }

  it('提取器看得见已知的字面量 (扫描器失明 = 守卫假绿)', () => {
    const found = borderRadiusLiterals('a { border-radius: 56px 56px 0 0; } b { border-radius: 50%; } c { border-radius: var(--radius-md); }')
    expect(found).toEqual(['56px 56px 0 0'])
  })

  it('⭐⭐⭐ F7-c: styles/**/*.css 里 border-radius 字面量 = 0', () => {
    const bad: string[] = []
    for (const file of CSS_FILES) {
      const css = readFileSync(file, 'utf-8')
      for (const value of borderRadiusLiterals(css)) {
        bad.push(`${file.replace(SRC, 'src')}: ${value}`)
      }
    }
    expect(
      bad,
      `样式层还有 ${bad.length} 处 border-radius 字面量 —— 它们不走 token ⇒ 改主题时它们不会跟着变:\n  - `
        + bad.join('\n  - ')
        + '\n  ⇒ 修法: 换成 var(--radius-*) (控件 --radius-md / 卡片 --radius-lg / 面板 --radius-xl)',
    ).toEqual([])
  })
})
