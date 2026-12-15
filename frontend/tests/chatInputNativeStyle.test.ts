/**
 * ============================================================
 * chatInputNativeStyle.test.ts — 聊天输入框原生样式收口 (2026-12-15)
 * ============================================================
 *
 * ⭐ 守的是浏览器逐态实测露出的原生/框架默认件:
 *   ① 常态: `body .ant-input` 内投影落在 Sender 内的 textarea 上 ⇒ 白色
 *      容器里又套一圈矩形内框 ("框中框");
 *   ② 聚焦: `body .ant-input:focus` 的内层 focus ring 叠在 Sender 焦点描边里
 *      ⇒ 双层焦点轮廓; 全局 `:focus-visible` 也会给 textarea 画 outline;
 *   ③ 自动填充: Chrome 盖浅蓝底 + 换文字色;
 *   ④ 禁用: 没有与场内一致的底色/占位/光标;
 *   ⑤ placeholder 不走 --text-disabled。
 *
 * ⭐ 为什么断言在样式层 (与 chatChips / chatInputFixed 同口径):
 *   jsdom 没有布局/计算样式 ⇒ 在 DOM 层断言颜色/投影恒绿 (判据失明)。
 *   真实浏览器复核见交付证据 (before/after-input-* 截图 + 计算样式)。
 *
 * ⚠️ 本守卫必须能自己红: 删掉对应声明 / 改回 token 外的字面量 ⇒ 断言失败。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { cssRuleBody as ruleBody } from './helpers/cssRule'

const SRC = join(__dirname, '..', 'src')
const CHAT_CSS = readFileSync(join(SRC, 'styles', 'views', 'chat.css'), 'utf-8')
const TOKENS_CSS = readFileSync(join(SRC, 'styles', 'tokens.css'), 'utf-8')

const COMPOSER_INPUT = '.chat-composer .ant-sender textarea.ant-sender-input'
const BANNER_INPUT = '.chat-stopped-banner .ant-sender textarea.ant-sender-input'

describe('聊天输入框 textarea 原生样式收口', () => {
  it('⭐⭐⭐ 两个分支的 textarea 都剥掉原生外观与内层投影', () => {
    for (const selector of [COMPOSER_INPUT, BANNER_INPUT]) {
      const body = ruleBody(CHAT_CSS, selector)
      expect(body, `chat.css 缺少 ${selector} 规则`).not.toBe('')
      expect(body, '没有收口原生 appearance').toMatch(/appearance:\s*none/)
      expect(body, '没有去掉原生边框/圆角').toMatch(/border:\s*0/)
      expect(body, '没有去掉常态的内层 box-shadow (框中框)').toMatch(/box-shadow:\s*none/)
      expect(body, '没有去掉原生 outline').toMatch(/outline:\s*none/)
      expect(body, '没有去掉 textarea 拖拽手柄').toMatch(/resize:\s*none/)
      expect(body, '文字没有走 --text-primary').toMatch(/color:\s*var\(--text-primary\)/)
      expect(body, '自动填充文字色没有走 --text-primary').toMatch(
        /-webkit-text-fill-color:\s*var\(--text-primary\)/,
      )
      expect(body, '光标颜色没有走 --text-primary').toMatch(
        /caret-color:\s*var\(--text-primary\)/,
      )
    }
  })

  it('⭐⭐ 聚焦/聚焦可见两种伪类都显式无 outline / 无内层投影', () => {
    for (const base of [COMPOSER_INPUT, BANNER_INPUT]) {
      for (const pseudo of [':focus', ':focus-visible']) {
        const body = ruleBody(CHAT_CSS, `${base}${pseudo}`)
        expect(body, `缺少 ${base}${pseudo} 规则`).not.toBe('')
        expect(body).toMatch(/outline:\s*none/)
        expect(body).toMatch(/box-shadow:\s*none/)
      }
    }
  })

  it('⭐⭐ 外层容器聚焦是单层焦点环: 描边走 --border-focus + 2px --brand-ring', () => {
    const body = ruleBody(CHAT_CSS, '.chat-composer .ant-sender:focus-within')
    expect(body, '缺少 .chat-composer .ant-sender:focus-within 规则').not.toBe('')
    expect(body).toMatch(/border-color:\s*var\(--border-focus\)/)
    expect(body).toMatch(/box-shadow:\s*0 0 0 2px var\(--brand-ring\)/)
    const after = ruleBody(CHAT_CSS, '.chat-composer .ant-sender:focus-within::after')
    expect(after, 'Sender 自带的 focus-within 会把 ::after 描边加粗, 必须收回 1px').toMatch(
      /border-width:\s*1px/,
    )
  })

  it('⭐⭐ placeholder 走 --text-disabled (不再用 AntD 默认的 0.25 灰)', () => {
    for (const selector of [`${COMPOSER_INPUT}::placeholder`, `${BANNER_INPUT}::placeholder`]) {
      const body = ruleBody(CHAT_CSS, selector)
      expect(body, `chat.css 缺少 ${selector}`).not.toBe('')
      expect(body).toMatch(/color:\s*var\(--text-disabled\)/)
      expect(body).toMatch(/-webkit-text-fill-color:\s*var\(--text-disabled\)/)
    }
    const globalBody = ruleBody(TOKENS_CSS, 'body .ant-input::placeholder')
    expect(globalBody, 'tokens.css 缺少全站 placeholder 兜底').not.toBe('')
    expect(globalBody).toMatch(/color:\s*var\(--text-disabled\)/)
  })

  it('⭐⭐ 自动填充: 1000px 内投影盖掉浅蓝底 + 文字回到 --text-primary', () => {
    for (const base of [COMPOSER_INPUT, BANNER_INPUT]) {
      const body = ruleBody(CHAT_CSS, `${base}:-webkit-autofill`)
      expect(body, `chat.css 缺少 ${base}:-webkit-autofill`).not.toBe('')
      expect(body).toMatch(/-webkit-box-shadow:\s*0 0 0 1000px var\(--bg-canvas\) inset/)
      expect(body).toMatch(/box-shadow:\s*0 0 0 1000px var\(--bg-canvas\) inset/)
      expect(body).toMatch(/-webkit-text-fill-color:\s*var\(--text-primary\)/)
    }
    const globalBody = ruleBody(TOKENS_CSS, 'body .ant-input:-webkit-autofill')
    expect(globalBody, 'tokens.css 缺少全站自动填充兜底').not.toBe('')
    expect(globalBody).toMatch(/0 0 0 1000px var\(--bg-canvas\) inset/)

    // ⭐ 聚焦 + 自动填充并存: 内投影不能把 body .ant-input:focus 的焦点环顶掉
    //   (:-webkit-autofill 是持久伪类 ⇒ 少了这条, 被自动填充的输入框一聚焦就丢焦点环)
    const globalFocusBody = ruleBody(TOKENS_CSS, 'body .ant-input:-webkit-autofill:focus')
    expect(globalFocusBody, 'tokens.css 缺少 聚焦+自动填充 共存规则').not.toBe('')
    expect(globalFocusBody, '聚焦 + 自动填充时丢了全站焦点环').toMatch(
      /0 0 0 2px var\(--brand-ring\)/,
    )
    expect(globalFocusBody).toMatch(/0 0 0 1000px var\(--bg-canvas\) inset/)
  })

  it('⭐⭐ 禁用态: 容器凹陷面 + 发丝边; 文字/占位走 --text-disabled + not-allowed', () => {
    const senderDisabled = ruleBody(CHAT_CSS, '.chat-composer .ant-sender.ant-sender-disabled')
    expect(senderDisabled, '缺少 Sender 禁用态规则').not.toBe('')
    expect(senderDisabled).toMatch(/background:\s*var\(--bg-hover\)/)
    expect(senderDisabled).toMatch(/border-color:\s*var\(--border-subtle\)/)

    const taDisabled = ruleBody(CHAT_CSS, `${COMPOSER_INPUT}:disabled`)
    expect(taDisabled, '缺少 textarea 禁用态规则').not.toBe('')
    expect(taDisabled).toMatch(/color:\s*var\(--text-disabled\)/)
    expect(taDisabled).toMatch(/-webkit-text-fill-color:\s*var\(--text-disabled\)/)
    expect(taDisabled).toMatch(/cursor:\s*not-allowed/)
  })
})
