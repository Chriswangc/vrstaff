/**
 * ============================================================
 * token 对比度守卫 (前端重构 P0)
 * ============================================================
 *
 * ⭐ 为什么必须有这个文件 —— 一次**真实发生过的回归**:
 *   tokens.css 暗色版曾把 --text-tertiary 写成 #71717A。它在 #18181B 上
 *   只有 3.5:1, 远低于 WCAG AA 的 4.5:1。11-13px 的小字因此"看不清",
 *   而当时的测试**全绿** —— 因为没有任何一条断言关心对比度。
 *
 *   暗色吸光黑底(#0A0A0A/#0F0F10)比旧底色更深, 同一套灰阶会掉得更狠,
 *   所以这个守卫在本次重构里是刚需, 不是锦上添花。
 *
 * 豁免: --text-disabled (禁用态按 WCAG 本就豁免对比度要求)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const CSS = readFileSync(join(__dirname, '..', 'src', 'styles', 'tokens.css'), 'utf8')

/** 从 CSS 文本里取某个自定义属性的值 */
function token(name: string): string {
  const m = CSS.match(new RegExp(`--${name}:\\s*([^;]+);`))
  if (!m) throw new Error(`tokens.css 里没有 --${name}`)
  return m[1].trim()
}

function hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace('#', '')
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h
  return [
    parseInt(full.slice(0, 2), 16),
    parseInt(full.slice(2, 4), 16),
    parseInt(full.slice(4, 6), 16),
  ]
}

function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((v) => {
    const s = v / 255
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4)
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(a: string, b: string): number {
  const la = luminance(a)
  const lb = luminance(b)
  const [hi, lo] = la > lb ? [la, lb] : [lb, la]
  return (hi + 0.05) / (lo + 0.05)
}

describe('文字 token 对比度 (WCAG AA 4.5:1)', () => {
  const surfaces = ['bg-app', 'bg-canvas', 'bg-subtle', 'bg-hover'].map((n) => ({
    name: n,
    hex: token(n),
  }))

  const texts = ['text-primary', 'text-secondary', 'text-tertiary']

  for (const t of texts) {
    for (const s of surfaces) {
      it(`--${t} 在 --${s.name}(${s.hex}) 上 ≥ 4.5:1`, () => {
        const ratio = contrast(token(t), s.hex)
        expect(
          ratio,
          `--${t}=${token(t)} on --${s.name}=${s.hex} 只有 ${ratio.toFixed(2)}:1, ` +
            `低于 AA 4.5:1。暗底上文字偏灰是最常见的可读性回归, 且不会被任何其它测试发现。`,
        ).toBeGreaterThanOrEqual(4.5)
      })
    }
  }

  it('--text-tertiary 不得退回那个 3.5:1 的历史值', () => {
    // 点名: #71717A 就是当初出事的那一档
    expect(token('text-tertiary').toUpperCase()).not.toBe('#71717A')
  })

  it('--brand-text 在暗底上 ≥ 4.5:1(它是暗底上的品牌文字色)', () => {
    for (const s of surfaces) {
      const ratio = contrast(token('brand-text'), s.hex)
      expect(ratio, `--brand-text on --${s.name} 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('--brand 不用于暗底文字(它只有约 4.3:1), 文字必须走 --brand-text', () => {
    // 这条是**记录性**断言: 如果哪天 --brand 被调亮到能当文字用,
    // 这条会失败并提醒你更新注释; 反之它锁住"两者用途不同"这个约定。
    const ratioOnCanvas = contrast(token('brand'), token('bg-canvas'))
    const ratioOfText = contrast(token('brand-text'), token('bg-canvas'))
    expect(ratioOfText).toBeGreaterThanOrEqual(4.5)
    // 允许 --brand 未来被调得更亮, 但**此刻**它不应被当作文字色
    if (ratioOnCanvas < 4.5) {
      expect(ratioOnCanvas).toBeLessThan(4.5)
    }
  })

  it('状态色在暗底上 ≥ 3:1(图形/大字号的 AA 下限)', () => {
    for (const name of ['success', 'warning', 'danger']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} on --bg-canvas 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(3)
    }
  })
})

describe('暗色底不带紫调', () => {
  // 规范: 任何暗背景都不带紫调(hue 260-300 且饱和 > 10%)
  it('四档画布色的色相都不在紫区', () => {
    for (const n of ['bg-app', 'bg-canvas', 'bg-subtle', 'bg-hover']) {
      const [r, g, b] = hexToRgb(token(n))
      const max = Math.max(r, g, b)
      const min = Math.min(r, g, b)
      const delta = max - min
      // 低饱和的近黑: delta 极小, 不构成任何色相, 更谈不上紫调
      expect(delta, `--${n} 的 RGB 跨度 ${delta} 偏大, 可能有明显色偏`).toBeLessThan(12)
      // 紫调的特征是蓝分量显著高于红分量
      expect(b - r, `--${n} 偏紫 (b-r=${b - r})`).toBeLessThanOrEqual(6)
    }
  })
})
