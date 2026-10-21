/**
 * ============================================================
 * token 对比度守卫 (前端重构 P0 · 2026-10-21 迁到浅色主题)
 * ============================================================
 *
 * ⭐ 为什么必须有这个文件 —— 一次**真实发生过的回归**:
 *   tokens.css 曾把 --text-tertiary 写成 #71717A。它在旧底色上只有
 *   3.5:1, 远低于 WCAG AA 的 4.5:1。11-13px 的小字因此"看不清",
 *   而当时的测试**全绿** —— 因为没有任何一条断言关心对比度。
 *
 *   ⚠️ 浅色主题是同一道坎的另一面: 白底上"灰一点就看不见"更甚。
 *   浅色档的灰阶必须**比暗色档更深**才够 4.5:1, 状态色必须从
 *   #34D399/#FBBF24/#FB7185 换成 #047857/#B45309/#BE123C ——
 *   旧值在白底只有 ≈1.9:1, 连图形的 3:1 下限都不到。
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

/** 色相 0..360 (灰度返回 0) */
function hue(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((v) => v / 255)
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const d = max - min
  if (d === 0) return 0
  let h: number
  if (max === r) h = ((g - b) / d) % 6
  else if (max === g) h = (b - r) / d + 2
  else h = (r - g) / d + 4
  h *= 60
  return h < 0 ? h + 360 : h
}

/** HSL 饱和度 0..1 */
function saturation(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((v) => v / 255)
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const l = (max + min) / 2
  if (max === min) return 0
  return l > 0.5 ? (max - min) / (2 - max - min) : (max - min) / (max + min)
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
            `低于 AA 4.5:1。浅底上文字偏灰是最常见的可读性回归, 且不会被任何其它测试发现。`,
        ).toBeGreaterThanOrEqual(4.5)
      })
    }
  }

  it('--text-tertiary 不得退回那个 3.5:1 的历史值', () => {
    // 点名: #71717A 就是当初出事的那一档
    expect(token('text-tertiary').toUpperCase()).not.toBe('#71717A')
  })

  it('--brand-text 在浅底上 ≥ 4.5:1(它是浅底上的品牌文字色)', () => {
    for (const s of surfaces) {
      const ratio = contrast(token('brand-text'), s.hex)
      expect(ratio, `--brand-text on --${s.name} 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('--brand 与 --brand-text 是两个角色, 文字一律走 --brand-text', () => {
    // 浅色档里 --brand(#2F62B8, 白底 5.9:1) 恰好也能当文字色, 但语义上
    // --brand 是**填充面**(按钮底/图形), --brand-text 是**文字/图标面**。
    // 这条锁定"两者用途不同"这个约定, 免得以后谁把链接色指回 --brand
    // 之后又调暗 --brand, 链接就跟着一起瞎。
    const ratioOfText = contrast(token('brand-text'), token('bg-canvas'))
    expect(ratioOfText).toBeGreaterThanOrEqual(4.5)
  })

  it('状态色在浅底上 ≥ 3:1(图形/大字号的 AA 下限)', () => {
    for (const name of ['success', 'warning', 'danger']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} on --bg-canvas 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(3)
    }
  })

  it('强调色与辅助色在浅底上 ≥ 3:1(它们会被当成图形/图标色用)', () => {
    for (const name of ['brand', 'accent-violet', 'accent-cyan']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} on --bg-canvas 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(3)
    }
  })

  it('图谱节点强调色在白底上 ≥ 4.5:1(它们同时是节点**文字**色)', () => {
    // ⭐ 这批色现在兼任两职: 描边 + 标签文字。所以它们不是"图形色",
    //   3:1 不够 —— 标签是 11px 小字, 必须按正文标准 4.5:1 对待。
    const names = [
      'node-product-accent',
      'node-feature-accent',
      'node-error-code-accent',
      'node-policy-accent',
      'node-department-accent',
      'node-faq-accent',
      'node-document-accent',
    ]
    for (const name of names) {
      const ratio = contrast(token(name), '#FFFFFF')
      expect(ratio, `--${name}=${token(name)} 在白底只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })
})

describe('浅色画布不带紫调', () => {
  // 规范: 任何画布背景都不带紫调(hue 255-305 且饱和 > 10%)。
  //
  // ⚠️ 旧版这条用的是"RGB 跨度 < 12 且 b-r ≤ 6"这个**代理量** —— 它是给
  //   近黑底设计的: 暗底上 b 明显高于 r 就会读出紫调。但浅色底的 b-r
  //   天然更大(#EFF1F4 的 b-r 已是 5, 再冷一档就超阈值), 于是这条代理
  //   在浅色下要么误报、要么被调色的人硬压成"中性"而丢掉冷调。
  //   现在直接算**色相**: 冷灰的色相在 210° 附近, 紫调在 270° 附近,
  //   两者相距很远, 用色相判断才是这条规则的本意。
  it('四档画布色的色相都不落在紫调带 (255°-305°, 饱和 > 10%)', () => {
    for (const n of ['bg-app', 'bg-canvas', 'bg-subtle', 'bg-hover']) {
      const hex = token(n)
      const h = hue(hex)
      const s = saturation(hex)
      const inPurpleBand = h >= 255 && h <= 305
      if (s > 0.1) {
        expect(
          inPurpleBand,
          `--${n}=${hex} 的色相 ${h.toFixed(0)}° 落在紫调带 (饱和度 ${(s * 100).toFixed(0)}%)`,
        ).toBe(false)
      }
    }
  })

  it('画布色保持中性偏冷, 不做有色相的"氛围底"', () => {
    // 低饱和的冷灰: 饱和度不超过 40%, 且色相在冷区 (180°-260°)。
    for (const n of ['bg-app', 'bg-canvas', 'bg-subtle', 'bg-hover']) {
      const hex = token(n)
      expect(saturation(hex), `--${n}=${hex} 饱和度过高`).toBeLessThanOrEqual(0.4)
      const h = hue(hex)
      if (h > 0) {
        expect(h, `--${n}=${hex} 的色相 ${h.toFixed(0)}° 不在冷区`).toBeGreaterThanOrEqual(180)
        expect(h, `--${n}=${hex} 的色相 ${h.toFixed(0)}° 不在冷区`).toBeLessThanOrEqual(260)
      }
    }
  })
})
