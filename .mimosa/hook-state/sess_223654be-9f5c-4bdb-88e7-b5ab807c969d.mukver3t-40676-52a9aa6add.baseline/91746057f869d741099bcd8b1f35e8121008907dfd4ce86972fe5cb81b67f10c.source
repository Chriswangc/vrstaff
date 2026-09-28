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
    useChatStore.getState().handleSSEEvent({
      type: 'transfer',
      to_agent: 'IT 服务台（技术支持）',
      from_role: 'IT工程师',
      reason: '高风险拒答',
      hotline: '6000',
      hours: '工作时间 9:00-18:00',
    })
    const t = useChatStore.getState().transfer
    expect(t).not.toBeNull()
    expect(t!.toAgent).toBe('IT 服务台（技术支持）')
    expect(t!.fromRole).toBe('IT工程师')
    expect(t!.hotline).toBe('6000')
    expect(t!.at).toBeGreaterThan(0)
  })

  it('字段缺失时有兜底, 不产生 undefined', () => {
    useChatStore.getState().handleSSEEvent({ type: 'transfer' })
    const t = useChatStore.getState().transfer!
    expect(t.toAgent).toBe('IT 服务台')
    expect(t.hotline).toBe('6000')
    expect(t.hours).toBe('工作时间 9:00-18:00')
  })

  it('role 事件切到接线员', () => {
    useChatStore.getState().handleSSEEvent({
      type: 'role', role: '接线员', badge: '线',
    })
    expect(useChatStore.getState().currentRole.name).toBe('接线员')
    expect(useChatStore.getState().currentRole.badge).toBe('线')
  })

  it('thinking_start 清空上一轮转交状态', () => {
    useChatStore.getState().handleSSEEvent({ type: 'transfer', to_agent: 'X' })
    expect(useChatStore.getState().transfer).not.toBeNull()
    useChatStore.getState().handleSSEEvent({ type: 'thinking_start' })
    expect(useChatStore.getState().transfer).toBeNull()
  })
})
