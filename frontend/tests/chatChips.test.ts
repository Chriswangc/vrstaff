/**
 * ============================================================
 * chatChips.test.ts — 推荐词 chip 与发送键 (2026-11-19 批次 UX-v3)
 *   设计 P0-10 (推荐词改 chip + 空态节奏) / P0-13 (发送键不再是圆球)
 * ============================================================
 *
 * ⭐⭐ 守的是设计 C-1 / C-6:
 *   · 推荐词此前是 `width: calc(50% - 6px)` 的**整宽带框长条**
 *     (实测 510px / 858px 不等) ⇒ 与下方真正的输入框在边框、圆角、高度上
 *     几乎同款 ⇒ 用户分不清"候选"与"输入"。
 *     ⇒ 改 chip 形态: 宽度内容自适应 + 左对齐 + 圆角 chip + hover 反馈。
 *   · 发送键此前是 antd X 的**圆形默认件** ⇒ 与全站 8px 圆角的控件语言
 *     不是一路 (TEAM.md「禁止框架默认长相」) ⇒ 8px 圆角深色方钮。
 *
 * ⭐⭐ 为什么这些断言在**源码层**:
 *   jsdom 没有布局引擎 ⇒ 量不出宽度/圆角 ⇒ DOM 层的形状断言恒绿
 *   (判据失明)。⇒ 形状在样式层断言 (机械可读), 像素级复核交给浏览器级
 *   (Playwright 实测: chip 宽度 214/200/276/144px 内容自适应、
 *   圆角 8px、发送键 32×32 圆角 8px), 见交付报告。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 它断言的是"推荐词不再用整宽长条"
 *   与"发送键不再有 50% 圆角"。
 *   ⭐ 2026-12-13 macOS Vibrancy: chip 从胶囊(9999px)收成 8px 圆角矩形
 *      (规范 "never rounded-full") ⇒ 断言同步, 并追加负向检查防止胶囊回流。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { cssRuleBody as ruleBody } from './helpers/cssRule'

const SRC = join(__dirname, '..', 'src')
const CHAT_CSS = readFileSync(join(SRC, 'styles', 'views', 'chat.css'), 'utf-8')
const CHAT_WINDOW = readFileSync(join(SRC, 'components', 'ChatWindow.tsx'), 'utf-8')

describe('推荐词 chip 形态 (设计 P0-10 / C-1)', () => {
  it('⭐⭐⭐ 推荐词**不再是**整宽长条 (width: calc(50% - 6px) 那种输入框形态)', () => {
    expect(
      CHAT_WINDOW,
      'ChatWindow.tsx 里还有 calc(50% - 6px) ⇒ 推荐词仍被渲染成输入框',
    ).not.toContain('calc(50% - 6px)')
  })

  it('⭐⭐⭐ 推荐词走样式层的建议卡 (形态只写一处)', () => {
    expect(CHAT_WINDOW, 'ChatWindow.tsx 没给 Prompts 挂建议卡类').toContain('chat-prompts')
    const body = ruleBody(CHAT_CSS, '.chat-prompts .ant-prompts-item')
    expect(body, 'chat.css 里没有 .chat-prompts .ant-prompts-item 规则').not.toBe('')
    const list = ruleBody(CHAT_CSS, '.chat-prompts .ant-prompts-list')
    expect(list, '建议卡没有进入响应式网格').toMatch(/display:\s*grid/)
    expect(body, '建议卡没有占满所在网格列').toMatch(/width:\s*100%/)
    expect(body, '建议卡高度不足以承载两行建议').toMatch(/min-height:\s*60px/)
    expect(body, '建议卡圆角没有使用面板档').toMatch(/border-radius:\s*var\(--radius-lg\)/)
    expect(body, '建议卡又变回胶囊了').not.toMatch(/radius-full/)
  })

  it('⭐⭐ chip 有 hover 反馈 (不是静态的一块底色)', () => {
    const hover = ruleBody(CHAT_CSS, '.chat-prompts .ant-prompts-item:hover')
    expect(hover, 'chip 没有 hover 规则').not.toBe('')
    expect(hover).toMatch(/background:/)
    expect(hover).toMatch(/border-color:/)
  })

  it('⭐⭐ 空态三块的垂直节奏归到样式层 (F-05-a: 三块像一组)', () => {
    const body = ruleBody(
      CHAT_CSS,
      '.chat-empty-welcome',
    )
    expect(body, 'chat.css 里没有空态欢迎区的规则').not.toBe('')
    // 欢迎区不再吃掉全部剩余高度 (flex:1) ⇒ 三块不再散在三个位置
    expect(body, '欢迎区仍是 flex:1 ⇒ 三块仍然散开').toMatch(/flex:\s*0\s+0\s+auto/)
    expect(body, '欢迎区仍被 margin-top:auto 推到底部').toMatch(/margin-top:\s*0/)
    const emptyScroll = ruleBody(CHAT_CSS, '.chat-empty-scroll')
    expect(emptyScroll, '空态内容没有作为一组垂直居中').toMatch(/justify-content:\s*center/)
  })
})

describe('发送键不再是圆球 (设计 P0-13 / C-6)', () => {
  it('⭐⭐⭐ 发送键是 8px 圆角的深色方钮', () => {
    const body = ruleBody(CHAT_CSS, '.ant-sender .ant-sender-actions-btn.ant-btn')
    expect(body, 'chat.css 里没有接管发送键的规则 ⇒ 还是 antd 的圆形默认件').not.toBe('')
    expect(body, '发送键圆角不是 8px').toMatch(/border-radius:\s*var\(--radius-md\)/)
    expect(body, '发送键底色不是品牌深色').toMatch(/background:\s*var\(--brand\)/)
    expect(body, '发送键没有摘掉圆形').not.toMatch(/border-radius:\s*50%/)
  })

  it('⭐⭐ 发送键的尺寸是 32×32 (与左栏折叠钮同一档)', () => {
    const body = ruleBody(CHAT_CSS, '.ant-sender .ant-sender-actions-btn.ant-btn')
    expect(body).toMatch(/width:\s*32px/)
    expect(body).toMatch(/height:\s*32px/)
  })
})
