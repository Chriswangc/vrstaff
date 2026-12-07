/**
 * chatStore transfer 状态测试
 *
 * 背景: 用户报「转交后就停止了, 且没有转交动画」。
 * 后端 safety 触发转人工时会下发 transfer 事件, 前端要:
 *   1. 存下转交信息 (供动画卡片渲染)
 *   2. 角色切到接线员
 *   3. 新一轮对话时清掉 —— 否则动画会一直挂着
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'

// ⚠️ 同 chatStoreThinking.test.ts: chat store 顶层 import 了 @ant-design/x,
//   它引 antd, antd 的 theme/useToken.js 用相对 directory import, 任何
//   vitest 配置都拦不住。本文件只测纯状态逻辑, 直接 mock 掉。
vi.mock('@ant-design/x', () => ({ XStream: class {} }))

const { useChatStore } = await import('../src/stores/chat')

describe('chatStore transfer', () => {
  beforeEach(() => {
    useChatStore.setState({ transfer: null, error: null })
  })

  it('初始无转交状态', () => {
    expect(useChatStore.getState().transfer).toBeNull()
  })

  it('transfer 事件写入状态', () => {
    // ⚠️ 用后端**真实下发**的受理组名, 不要凭空编一个。
    //   这里曾写 'IT 服务台（技术支持）' —— 那是 safety.py 正文模板里的措辞,
    //   而 transfer 事件的 to_agent 来自 chat.py 的 _transfer_payload。
    //   两个来源不一致时, 测试照样绿(它只断言"写进去了"),
    //   却把一个后端根本不产出的值固化成了"契约"。
    useChatStore.getState().handleSSEEvent({
      type: 'transfer',
      to_agent: 'IT 服务台（技术支持）',
      from_role: 'IT工程师',
      reason: '系统无法直接解答该问题',
      hotline: '6000',
      hours: '工作时间 9:00-18:00',
    })
    const t = useChatStore.getState().transfer
    expect(t).not.toBeNull()
    expect(t!.toAgent).toBe('IT 服务台（技术支持）')
    expect(t!.fromRole).toBe('IT工程师')
    expect(t!.reason).toBe('系统无法直接解答该问题')
    expect(t!.hotline).toBe('6000')
    expect(t!.at).toBeGreaterThan(0)
  })

  it('字段缺失时有兜底, 不产生 undefined', () => {
    useChatStore.getState().handleSSEEvent({ type: 'transfer' })
    const t = useChatStore.getState().transfer!
    // 契约是"不产生 undefined"—— 组件直接读这些字段渲染转交卡片
    expect(t.toAgent).toBeDefined()
    expect(t.hotline).toBeDefined()
    expect(t.hours).toBeDefined()
    expect(t.reason).toBeDefined()
    expect(t.fromRole).toBeDefined()

    // ⚠️ 兜底**不得**是领域硬编码。
    //   此前这里是前端第 3 份热线副本（后端 safety/fusion/chat 另有两份），
    //   断言把 'IT 服务台' / '6000' 写死，等于要求前端继续维护领域文案 ——
    //   换领域时这行测试会绿着，而界面显示的是旧领域的热线。
    //   真值一律由后端从 DomainProfile 下发。
    for (const v of [t.toAgent, t.hotline, t.hours]) {
      expect(v).not.toBe('IT 服务台')
      expect(v).not.toBe('6000')
      expect(v).not.toBe('工作时间 9:00-18:00')
    }
  })

  it('role 事件已退役: 切不动角色（currentRole 保持默认）', () => {
    // ⚠️ 2026-12-08（切片 4 · 4-8）: 原来这里断言「role 事件切到接线员」。
    //   后端 SSE 事件类型全集里**没有** `role`（`app/api/chat.py` 共 15 种）
    //   ⇒ 那条断言固化的是**永远不会发生的契约** ⇒ 改为退役口径:
    //   前端不许再靠 role 事件切身份（转接走 `transfer` 事件 + 岗位档）。
    const before = useChatStore.getState().currentRole
    useChatStore.getState().handleSSEEvent({
      type: 'role', role: '接线员', badge: '线',
    })
    expect(useChatStore.getState().currentRole).toEqual(before)
  })

  it('thinking_start 清空上一轮转交状态', () => {
    useChatStore.getState().handleSSEEvent({ type: 'transfer', to_agent: 'X' })
    expect(useChatStore.getState().transfer).not.toBeNull()
    useChatStore.getState().handleSSEEvent({ type: 'thinking_start' })
    expect(useChatStore.getState().transfer).toBeNull()
  })

  it('resetTransient 清空转交状态 (会话切换时调用)', () => {
    // ⚠️ 转交卡片是**瞬时态**: 描述"刚刚这一轮发生了什么", 不属于会话数据。
    //   切换会话时若不清, 在 A 会话触发过转人工后切到 B, B 的第一条 AI 消息上
    //   会挂着 A 的转接动画 —— 用户看到一个从未发生的转接。
    useChatStore.getState().handleSSEEvent({ type: 'transfer', to_agent: 'X' })
    useChatStore.getState().handleSSEEvent({
      type: 'step', step: 'intent_recognition', label: '意图识别', desc: '',
    })
    expect(useChatStore.getState().transfer).not.toBeNull()

    useChatStore.getState().resetTransient()

    expect(useChatStore.getState().transfer).toBeNull()
    expect(useChatStore.getState().thinkingSteps).toEqual([])
    expect(useChatStore.getState().thinkingNow).toBeNull()
  })
})
