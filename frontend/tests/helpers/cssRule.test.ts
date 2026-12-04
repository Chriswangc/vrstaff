/**
 * ============================================================
 * helpers/cssRule.test.ts — 规则体取样 helper 的**自测**
 * ============================================================
 *
 * ⭐⭐ 为什么 helper 自己也要测:
 *   2026-11-20 真实事故 —— UX-v4 给 chat.css 加了 480px 窄屏档后,
 *   cssRuleBody 把 480 档里的同名选择器当成了"生效的那条",
 *   于是 chatChips.test.ts 量到 padding-left/right 而不是
 *   基础规则的 flex: 0 0 auto ⇒ 假红 1 条。
 *
 *   ⇒ helper 一旦"量错规则体", 上层守卫会集体失明, 而失明**不会自己报错**。
 *   ⇒ 这里把口径逐条钉住, 并保证每条**能红** (见交付报告的变异探针)。
 * ============================================================
 */

import { describe, it, expect } from 'vitest'
import { cssRuleBody, cssRuleBodyInMedia } from './cssRule'

describe('cssRuleBody —— 取样口径', () => {
  it('⭐⭐⭐ 顶层规则取**最后一条** (同权重后者生效)', () => {
    const css = '.a { color: red; }\n.a { color: blue; }'
    expect(cssRuleBody(css, '.a')).toContain('blue')
  })

  it('⭐⭐⭐ 媒体查询里的同名选择器**不**覆盖顶层取样 (2026-11-20 事故)', () => {
    const css = [
      '.x { flex: 0 0 auto; margin-top: auto; }',
      '@media (max-width: 480px) { .x { padding-left: var(--space-3); } }',
    ].join('\n')
    expect(cssRuleBody(css, '.x')).toContain('flex: 0 0 auto')
    expect(cssRuleBody(css, '.x')).not.toContain('padding-left')
  })

  it('⭐⭐ 注释里提到的选择器不被当成规则', () => {
    const css = '/* 这里提到 .a 的说明 */\n.a { color: green; }'
    expect(cssRuleBody(css, '.a')).toContain('green')
  })

  it('⭐⭐ 选择器列表里的成员也能取到', () => {
    const css = '.a,\n.b { padding: 0; }'
    expect(cssRuleBody(css, '.b')).toContain('padding: 0')
  })

  it('⭐ 找不到时返回空串', () => {
    expect(cssRuleBody('.a { color: red; }', '.zzz')).toBe('')
  })
})

describe('cssRuleBodyInMedia —— 断点口径', () => {
  const css = [
    '.x { flex: 0 0 auto; }',
    '@media (max-width: 768px) { .x { max-width: 100%; } }',
    '@media (max-width: 480px) { .x { padding-left: var(--space-3); } }',
  ].join('\n')

  it('⭐⭐⭐ 取到指定断点里的那条规则', () => {
    expect(cssRuleBodyInMedia(css, '.x', 'max-width: 480px')).toContain('padding-left')
    expect(cssRuleBodyInMedia(css, '.x', 'max-width: 768px')).toContain('max-width: 100%')
  })

  it('⭐⭐ 断点里没有这条选择器时返回空串', () => {
    expect(cssRuleBodyInMedia(css, '.nope', 'max-width: 480px')).toBe('')
  })

  it('⭐⭐ 断点条件写子串也能命中', () => {
    expect(cssRuleBodyInMedia(css, '.x', '480px')).toContain('padding-left')
  })
})
