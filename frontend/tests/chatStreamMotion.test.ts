/**
 * ============================================================
 * chatStreamMotion.test.ts — 回答过程动效的两处回归守卫 (2026-12-15)
 * ============================================================
 *
 * 浏览器级实测 (受控 SSE) 确认的两处缺陷:
 *   ① 发送任意新问题瞬间, **全部历史 AI 消息**的操作条整批消失 (实测 4→0,
 *      收尾 0→5) —— 原因是条件写成 `msg.content && !isStreaming` (全局),
 *      应只隐藏"正在流式的那一条"(最后一条)。
 *   ② 回答收尾后**没有重新钉底**: sources 面板挂载 / TraceRail 自动收起 /
 *      操作条与追问词出现 / 状态横幅改变高度, 但旧滚动 effect 只依赖
 *      `[messages.length, lastContent, thinkingSteps.length]` ⇒ 实测距底
 *      259px, 答案结尾 (代码块 + 操作条) 被顶出可视区。
 *      ⇒ 需要 ResizeObserver 同时观测滚动容器与内容列; 仅在 stick=true 时钉底。
 *
 * ⭐ 为什么在源码层断言: ChatWindow 会把整条 @ant-design/x + antd 链路拖进
 *   jsdom (单用例 ~6s, 整文件 60s+, 见 entryOutcome/fetchStateConsumers 注释)
 *   ⇒ 渲染级回归由真实浏览器探针覆盖; 这里钉住接线落点, 防止改回旧条件。
 * ⚠️ 本守卫必须能自己红: 条件改回 `!isStreaming` 或去掉 ResizeObserver ⇒ 失败。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const CHAT_WINDOW = readFileSync(
  join(__dirname, '..', 'src', 'components', 'ChatWindow.tsx'),
  'utf-8',
)

describe('回答过程动效 · 回归守卫', () => {
  it('⭐⭐⭐ 流式期只隐藏最后一条 AI 的操作条, 历史消息保持可见', () => {
    const normalized = CHAT_WINDOW.replace(/\s+/g, ' ')
    expect(
      normalized,
      'AI 操作条条件改回了全局 !isStreaming ⇒ 发送瞬间历史消息操作条会整批消失',
    ).toContain('...(msg.content && (!isStreaming || !isLast)')
    expect(
      normalized,
      '找不到新的 footer 条件 ⇒ 断言本身失效 (守卫会假绿)',
    ).toContain('重新生成')
  })

  it('⭐⭐⭐ 收尾/来源/收起引起的高度变化由 ResizeObserver 重新钉底', () => {
    const normalized = CHAT_WINDOW.replace(/\s+/g, ' ')
    expect(normalized, '没有 ResizeObserver ⇒ 收尾后不会重新钉底').toContain(
      'new ResizeObserver(pin)',
    )
    expect(normalized, '必须 observe 滚动容器 (视口高度变化)').toContain('ro.observe(el)')
    expect(normalized, '必须 observe 内容列 (内容高度变化)').toContain(
      'if (contentRef.current) ro.observe(contentRef.current)',
    )
    expect(normalized, '必须 cleanup 断开 observer').toContain('ro.disconnect()')
  })

  it('⭐⭐ 钉底只在用户位于底部时生效 (上翻阅读不被拽回底部)', () => {
    // 找 ResizeObserver 前的那段 pin 定义
    const pinMatch = /const pin = \(\) => \{([\s\S]*?)\n\s*\}/.exec(CHAT_WINDOW)
    expect(pinMatch, '找不到 pin 回调 —— 守卫判据失效').not.toBeNull()
    const pinBody = pinMatch![1]
    expect(pinBody, 'pin 没有检查 stickToBottomRef ⇒ 用户上翻读历史会被拽回底部').toMatch(
      /if \(stickToBottomRef\.current\)/,
    )
    expect(pinBody).toMatch(/scrollTop = el\.scrollHeight/)
  })

  it('⭐ jsdom 无 ResizeObserver 时必须安全跳过 (测试环境不炸)', () => {
    expect(CHAT_WINDOW).toMatch(/typeof ResizeObserver === 'undefined'/)
  })

  it('⭐⭐ 内容列必须挂 contentRef, 且旧的滚动 effect 不能删', () => {
    expect(CHAT_WINDOW.replace(/\s+/g, ' ')).toMatch(
      /ref=\{contentRef\}\s+className="chat-content-column"/,
    )
    // 旧 effect 承担"新消息到达第一帧"的同帧钉底 + jsdom 环境兜底
    expect(CHAT_WINDOW.replace(/\s+/g, ' ')).toContain(
      '}, [messages.length, lastContent, thinkingSteps.length])',
    )
  })
})
