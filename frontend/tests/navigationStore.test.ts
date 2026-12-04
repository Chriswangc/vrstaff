/**
 * navigationStore.test.ts — 引用来源跳转通道
 *
 * 锁定的契约:
 *   1. jumpToDocument 一次原子设置 视图 + 目标文档 (不能拆成两步,
 *      否则会出现"切过去了但没定位"或"定位了但视图没切")
 *   2. consume* 取走即清空 —— 否则离开知识库再回来会重复滚动+高亮
 *   3. 默认值 null 表示无请求 (不订阅时不应触发任何副作用)
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { useNavigationStore } from '../src/stores/navigation'

beforeEach(() => {
  useNavigationStore.setState({ pendingView: null, pendingDocId: null })
})

describe('navigation store · 跳转请求', () => {
  it('初始无任何待处理请求', () => {
    const s = useNavigationStore.getState()
    expect(s.pendingView).toBeNull()
    expect(s.pendingDocId).toBeNull()
  })

  it('⭐ jumpToDocument 原子设置 视图 + 文档 (默认切到知识库)', () => {
    useNavigationStore.getState().jumpToDocument('doc_abc123')
    const s = useNavigationStore.getState()
    expect(s.pendingView).toBe('docs')
    expect(s.pendingDocId).toBe('doc_abc123')
  })

  it('jumpToDocument 可指定目标视图', () => {
    useNavigationStore.getState().jumpToDocument('doc_x', 'chat')
    expect(useNavigationStore.getState().pendingView).toBe('chat')
  })

  it('jumpToView 只切视图, 不带文档', () => {
    useNavigationStore.getState().jumpToView('graph')
    const s = useNavigationStore.getState()
    expect(s.pendingView).toBe('graph')
    expect(s.pendingDocId).toBeNull()
  })
})

describe('navigation store · 消费即清空', () => {
  it('⭐ consumePendingDoc 取走目标并清空 (防重复滚动高亮)', () => {
    useNavigationStore.getState().jumpToDocument('doc_1')
    expect(useNavigationStore.getState().consumePendingDoc()).toBe('doc_1')
    expect(useNavigationStore.getState().pendingDocId).toBeNull()
    // 第二次消费必须拿不到, 否则离开再回来会重复定位
    expect(useNavigationStore.getState().consumePendingDoc()).toBeNull()
  })

  it('consumeView 清空视图请求', () => {
    useNavigationStore.getState().jumpToDocument('doc_1')
    useNavigationStore.getState().consumeView()
    expect(useNavigationStore.getState().pendingView).toBeNull()
    // 文档目标不受影响 —— 两个字段是各自独立的通道
    expect(useNavigationStore.getState().pendingDocId).toBe('doc_1')
  })

  it('consumeView 不影响 pendingDocId (视图与定位互不吞)', () => {
    useNavigationStore.getState().jumpToDocument('doc_2')
    useNavigationStore.getState().consumeView()
    expect(useNavigationStore.getState().consumePendingDoc()).toBe('doc_2')
  })

  it('无请求时 consume 返回 null, 不抛错', () => {
    const s = useNavigationStore.getState()
    expect(s.consumePendingDoc()).toBeNull()
    expect(() => s.consumeView()).not.toThrow()
  })
})
