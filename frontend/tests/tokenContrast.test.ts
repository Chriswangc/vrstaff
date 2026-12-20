/**
 * ============================================================
 * token 对比度守卫 — 中性灰单主题 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ⭐ 为什么必须有这个文件 —— 一次**真实发生过的回归**:
 *   tokens.css 曾把 --text-tertiary 写成 #71717A (旧底色上 3.5:1,
 *   远低于 WCAG AA 的 4.5:1), 11-13px 小字"看不清", 而当时的测试全绿。
 *
 * ⭐ 2026-10-26 双主题时每条断言在浅/深两档各跑一遍; 2026-10-29 单主题化
 *   之后只剩一档 —— 但**断言本身一条都不许少**: 少一档不是"简化",
 *   是把"灰一点就看不见"这个失败模式又放回来了。
 *
 * AA 化取舍 (记录在案, 别当缺陷改; 2026-12-21 按 DocCRM 对齐重算):
 *   · DocCRM 次要文字 #64748B 在页面底 #F3F7FF 上只有 4.43:1、凹陷面 4.23:1,
 *     取同色相加深一档 #5B6B82 (第三档 #5E6E84);
 *   · DocCRM 禁用 #9AA7B8 只能作 disabled/占位 (WCAG 豁免), 落在 --text-disabled;
 *   · 浅青 #379392 (VRstaff 检索青) 白底 ≈2.9:1 —— **只作图形/大字/soft 底**,
 *     文字用途一律走 --accent-cyan (本文件钉死这条分界);
 *   · 品牌浅一档 --brand-hover #168CE6 放白字只有 3.5:1 —— 只作图形 (边框/图标),
 *     带文字的动作面走加深的 --brand-active / --brand-pressed;
 *   · ⭐ 语义色图形档 (TDesign -5: #2BA471/#E37318/#D54941) 白底 3.1~4.3:1,
 *     文字用途一律走同色相加深的 -7 档 (--risk-*-text = --success/--warning/--danger)。
 *
 * 豁免: --text-disabled (禁用态按 WCAG 本就豁免对比度要求)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const CSS = readFileSync(join(__dirname, '..', 'src', 'styles', 'tokens.css'), 'utf8')

/** 取指定选择器块的文本 (单主题: 只有 :root) */
function blockOf(selector: string): string {
  const re = new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{([\\s\\S]*?)\\}', '')
  const mm = CSS.match(re)
  if (!mm) throw new Error(`tokens.css 没有 ${selector} 块`)
  return mm[1]
}

const ROOT = blockOf(':root')

/** 从指定块里取 token 值 */
function token(name: string, block: string = ROOT): string {
  const m = block.match(new RegExp(`--${name}:\\s*([^;]+);`))
  if (!m) throw new Error(`块里没有 --${name}`)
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

const SURFACES = ['bg-app', 'bg-canvas', 'bg-subtle', 'bg-hover'].map((n) => ({
  name: n,
  hex: token(n),
}))

describe('文字 token 对比度 (WCAG AA 4.5:1)', () => {
  const texts = ['text-primary', 'text-secondary', 'text-tertiary']

  for (const t of texts) {
    for (const s of SURFACES) {
      it(`--${t} 在 --${s.name}(${s.hex}) 上 ≥ 4.5:1`, () => {
        const ratio = contrast(token(t), s.hex)
        expect(
          ratio,
          `--${t}=${token(t)} on --${s.name}=${s.hex} 只有 ${ratio.toFixed(2)}:1。` +
            `小字"看不清"是这个守卫存在的唯一理由 —— 灰一点就会原样回归。`,
        ).toBeGreaterThanOrEqual(4.5)
      })
    }
  }

  it('--brand-text 在各表面 ≥ 4.5:1', () => {
    for (const s of SURFACES) {
      const ratio = contrast(token('brand-text'), s.hex)
      expect(ratio, `brand-text on ${s.name} 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('--brand (主色) 在面板底 ≥ 4.5:1 (它也是实心按钮的底)', () => {
    for (const s of SURFACES) {
      const ratio = contrast(token('brand'), s.hex)
      expect(ratio, `brand on ${s.name} 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('风险文字档 (--risk-*-text) 在面板底 ≥ 4.5:1', () => {
    for (const name of ['risk-safe-text', 'risk-review-text', 'risk-warn-text', 'risk-off']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} on bg-canvas 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('状态色在面板底 ≥ 3:1 (图形/大字号 AA 下限)', () => {
    for (const name of ['success', 'warning', 'danger']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} on bg-canvas 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(3)
    }
  })

  it('表面色是「近白的冷调淡蓝」: 着色强度 ≤ 6%、色相在冷区、不带紫调', () => {
    // ⭐ 2026-12-21 DocCRM 对齐: 页面底 #F3F7FF 是**淡蓝白** (DocCRM 同款),
    //   旧口径「中性灰、不做氛围底」随之改为「着色强度有上限」。
    //   ⚠️ 不能用 HSL 饱和度来量: 近白色调的相对饱和度天然接近 1.0
    //   (#F3F7FF 的 S=100%), 量不出"淡" —— 这里量的是**着色强度**
    //   (max−min / 255): 6% 意味着最深通道与最浅通道只差约 15 级。
    const TINT_MAX = 0.06
    const tint = (hex: string) => {
      const [r, g, b] = hexToRgb(hex)
      return (Math.max(r, g, b) - Math.min(r, g, b)) / 255
    }
    // 量具自检: 它看得见"淡"与"浓"
    expect(tint('#F3F7FF')).toBeCloseTo(12 / 255, 5)
    expect(tint('#FFFFFF')).toBe(0)
    expect(tint('#DBEAFE')).toBeGreaterThan(TINT_MAX)
    for (const n of ['bg-app', 'bg-canvas', 'bg-subtle', 'bg-hover']) {
      const hex = token(n)
      expect(tint(hex), `--${n}=${hex} 着色过浓`).toBeLessThanOrEqual(TINT_MAX)
      const h = hue(hex)
      if (h > 0) {
        expect(h, `--${n}=${hex} 色相不在冷区`).toBeGreaterThanOrEqual(200)
        expect(h, `--${n}=${hex} 色相不在冷区`).toBeLessThanOrEqual(240)
        expect(!(h >= 255 && h <= 305), `--${n}=${hex} 落在紫调带`).toBe(true)
      }
    }
  })

  it('动作面: 白字在 --brand / --brand-active / --brand-pressed 上 ≥ 4.5:1; --brand-hover 只作图形', () => {
    for (const name of ['brand', 'brand-active', 'brand-pressed']) {
      expect(contrast('#FFFFFF', token(name)), `白字 on --${name}`).toBeGreaterThanOrEqual(4.5)
    }
    // 分界: 浅一档放白字不达标 ⇒ 它不能被当成按钮底 (antdTheme 的映射由 themeTokens 守卫钉住)
    expect(contrast('#FFFFFF', token('brand-hover'))).toBeLessThan(4.5)
  })

  it('--success/--warning/--danger 直接作小字用 ⇒ 在面板底 ≥ 4.5:1 (不只是图形档的 3:1)', () => {
    for (const name of ['success', 'warning', 'danger']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} on bg-canvas 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('语义色图形档 (TDesign -5) 过 3:1 的图形下限, 且仍低于 4.5:1 (图形/文字分界不失效)', () => {
    for (const name of ['risk-safe', 'risk-review', 'risk-warn']) {
      const ratio = contrast(token(name), token('bg-canvas'))
      expect(ratio, `--${name} 图形档在白底只有 ${ratio.toFixed(2)}:1, 低于 3:1`).toBeGreaterThanOrEqual(3)
    }
  })
})

describe('语义色的 AA 化分界 (钉死, 别当缺陷改)', () => {
  it('浅青 #379392 只作图形档: 白底 < 4.5:1, 所以文字用途必须走 --accent-cyan', () => {
    const ratio = contrast(token('brand-secondary'), token('bg-canvas'))
    expect(ratio).toBeLessThan(4.5)
    // 文字档必须真的过 AA —— 否则"分界"只是换了个不合格的值
    expect(contrast(token('accent-cyan'), token('bg-canvas'))).toBeGreaterThanOrEqual(4.5)
  })

  it('风险四级图形档只作图形 (白底 < 4.5:1) —— 文字走 *-text 档', () => {
    for (const name of ['risk-safe', 'risk-review', 'risk-warn']) {
      expect(
        contrast(token(name), token('bg-canvas')),
        `--${name} 图形档在白底过 4.5:1 ⇒ 它就可以被当文字色用了 (分界失效)`,
      ).toBeLessThan(4.5)
    }
  })

  it('语义色文字档在**各自的浅底**上也过 4.5:1 (SemanticTag = 文字 + 浅底成对出现)', () => {
    const pairs: Array<[string, string]> = [
      ['success', 'success-soft'],
      ['warning', 'warning-soft'],
      ['danger', 'danger-soft'],
      ['risk-safe-text', 'success-soft'],
      ['risk-review-text', 'warning-soft'],
      ['risk-warn-text', 'danger-soft'],
    ]
    for (const [fg, bg] of pairs) {
      const ratio = contrast(token(fg), token(bg))
      expect(ratio, `--${fg} on --${bg} 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('代码块恒暗: --code-bg 比 bg-canvas 暗, 代码文字在代码底上 ≥ 4.5:1', () => {
    expect(luminance(token('code-bg'))).toBeLessThan(luminance(token('bg-canvas')))
    // 代码文字在代码底上也要能读 (12px 等宽小字, AA 不打折)
    expect(contrast(token('code-color'), token('code-bg'))).toBeGreaterThanOrEqual(4.5)
  })

  it('图谱节点强调色在节点底上 ≥ 4.5:1 (它们兼任标签文字色)', () => {
    const names = [
      'node-product-accent', 'node-feature-accent', 'node-error-code-accent',
      'node-policy-accent', 'node-department-accent', 'node-faq-accent',
      'node-document-accent',
    ]
    for (const name of names) {
      const ratio = contrast(token(name), token('node-fill'))
      expect(ratio, `--${name} on node-fill 只有 ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('--text-disabled 保持豁免档 (不参与 4.5 断言, 但必须与 primary 拉开层级)', () => {
    const d = luminance(token('text-disabled'))
    const p = luminance(token('text-primary'))
    expect(Math.abs(p - d), 'disabled 与 primary 拉不开层级').toBeGreaterThan(0.1)
  })
})
