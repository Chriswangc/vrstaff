/**
 * ============================================================
 * tokens.gen.ts 与 tokens.css 同步性守卫 (单档, 2026-10-29)
 * ============================================================
 *
 * ⭐ 为什么必须有它: tokens.gen.ts 是 gen-tokens.mjs 从 tokens.css 生成的
 *   投影。生成链唯一的失败模式是"生成物陈旧" —— 有人改了 tokens.css 却忘了
 *   跑 gen:tokens, antdTheme 就静默漂移到旧配色, 界面上看不出任何异常。
 *
 * 做法: 测试内重新执行 gen-tokens.mjs 导出的解析逻辑 (parseThemeTokens),
 *   与仓库里的生成物逐键比对 —— 陈旧即红。
 *
 * (predev/prebuild 钩子会自动生成, 但 vitest 不挂 npm 钩子, 所以这条
 *   守卫是生成物新鲜度的唯一执行面。)
 *
 * ⭐ 2026-10-29 单主题化: 解析只认 :root 一块, 生成物只留 tokens 一张表。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { parseThemeTokens, camelCase, generateTokensSource } from '../scripts/gen-tokens.mjs'
import { tokens } from '../src/theme/tokens.gen'

const CSS_PATH = join(__dirname, '..', 'src', 'styles', 'tokens.css')

describe('tokens.gen.ts 与 tokens.css 同步 (单档)', () => {
  const parsed = parseThemeTokens(readFileSync(CSS_PATH, 'utf8'))

  it('解析到了足够多的 token (解析逻辑没坏, 否则下面全空跑)', () => {
    expect(Object.keys(parsed).length).toBeGreaterThan(50)
  })

  it('⭐ 生成物只导出**一张**表 (darkTokens / themeTokenMaps 已退场)', () => {
    const gen = readFileSync(join(__dirname, '..', 'src', 'theme', 'tokens.gen.ts'), 'utf8')
    expect(gen).not.toMatch(/export const darkTokens/)
    expect(gen).not.toMatch(/themeTokenMaps/)
    expect(gen).not.toMatch(/data-theme/)
  })

  it('表覆盖 :root 的每一个自定义属性 (不缺键)', () => {
    const missing = Object.keys(parsed)
      .map((name) => camelCase(name))
      .filter((key) => !(key in tokens))
    expect(missing, '这些 token 在 :root 有定义但生成物里没有 → 重新跑 npm run gen:tokens').toEqual([])
  })

  it('生成物的每个值与 tokens.css 逐字一致 (不陈旧)', () => {
    const stale: string[] = []
    for (const [name, value] of Object.entries(parsed)) {
      const key = camelCase(name) as keyof typeof tokens
      if (tokens[key] !== value) stale.push(`${name}: 生成物=${tokens[key]} / tokens.css=${value}`)
    }
    expect(stale, '生成物与 tokens.css 不一致 → 重新跑 npm run gen:tokens').toEqual([])
  })

  it('生成物没有 tokens.css 之外的幽灵键 (不多键)', () => {
    const cssKeys = new Set(Object.keys(parsed).map(camelCase))
    const ghost = Object.keys(tokens).filter((k) => !cssKeys.has(k))
    expect(ghost, '生成物幽灵键').toEqual([])
  })

  it('生成器对当前 tokens.css 的输出与仓库生成物逐字节一致', () => {
    // 终极口径: 就算键值都没错, 生成器逻辑改了也可能产出不同格式。
    // 与文件全文比对, 格式漂移同样红。
    const regenerated = generateTokensSource(parsed)
    const committed = readFileSync(join(__dirname, '..', 'src', 'theme', 'tokens.gen.ts'), 'utf8')
    expect(committed).toBe(regenerated)
  })
})
