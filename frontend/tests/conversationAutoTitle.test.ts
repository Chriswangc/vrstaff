/**
 * ============================================================
 * conversationAutoTitle.test.ts — 会话"首次自动命名"必须落库
 * ============================================================
 *
 * ⭐ 守的是 2026-10-29 浏览器级回归抓到的真实缺陷:
 *   用户发第一条消息 → 左栏里那条会话显示的是**首条消息的前 20 字**
 *   (addMessage 在内存里改的名) ⇒ 看起来命名成功。
 *   但后端存的标题还是占位名"新对话" ⇒ **刷新一下, 话题名就没了**。
 *
 *   浏览器级实测证据(降级档, 真实后端):
 *     发送后本地左栏: "E2E 探针: 报销额度标准是多少"
 *     GET /api/conversations → {"title":"新对话","message_count":2}
 *     刷新后左栏: "新对话"
 *
 * ⭐ 为什么"改完名就立刻 PATCH"不行:
 *   此刻后端**还没有这条会话** —— 它在请求入口处(响应头发出之前)才 ensure
 *   出来。立刻 PATCH 会 404, 而 rename() 吞掉异常只改本地 ⇒ 标题照样丢。
 *   ⇒ 契约是两段式: 先记 pendingTitle, 等响应头到达再 flushPendingTitle。
 *
 * ⚠️ 这些断言守的是**效果**(标题真的到后端了), 不是机制
 *   (比如"必须调了某个函数") —— 换一种实现方式也不该让守卫变红。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { useConversationStore } from '../src/stores/conversation'

// ⚠️ 必须整体 mock 模块: store 内部是具名导入, ESM 的绑定在**模块加载时**
//   就定了, spyOn 改不动组件/store 内部拿到的那个引用。
vi.mock('../src/api/chat', () => ({
  getConversations: vi.fn(async () => ({ conversations: [], total: 0 })),
  getConversation: vi.fn(async () => ({ id: 'x', title: 'x', created_at: '' })),
  deleteConversation: vi.fn(async () => ({ ok: true })),
  renameConversation: vi.fn(async () => ({ ok: true, id: 'x', title: 'x' })),
  pinConversation: vi.fn(async () => ({ ok: true, id: 'x', pinned: false })),
  // ⚠️ store 也 import 了它(改名时"先把草稿建出来")—— 少一个会直接
  //   "No matching export" 报错, 不是断言失败(那会让失败原因指错方向)。
  createConversation: vi.fn(async () => ({ id: 'x', title: 'x', created_at: '' })),
}))

import { renameConversation } from '../src/api/chat'

const mockRename = vi.mocked(renameConversation)

/** 建一个占位标题的会话 (与 UI 的「新建会话」一致)。 */
function newPlaceholderConversation() {
  useConversationStore.getState().create()
  const id = useConversationStore.getState().activeConversationId!
  return id
}

beforeEach(() => {
  useConversationStore.setState({ conversations: [], activeConversationId: null })
  mockRename.mockReset()
  mockRename.mockResolvedValue({ ok: true, id: 'x', title: 'x' })
})

describe('会话首次自动命名 · 落库契约', () => {
  it('⭐ 首条用户消息 → 本地改名, 并记下待落库的标题', () => {
    const id = newPlaceholderConversation()
    useConversationStore.getState().addMessage({
      id: 'm1',
      role: 'user',
      content: '报销额度标准是多少',
      created_at: new Date().toISOString(),
    })

    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.title).toBe('报销额度标准是多少')
    expect(conv.pendingTitle, '改名了却没记下待落库的标题').toBe('报销额度标准是多少')
  })

  it('⭐⭐ flushPendingTitle → 标题真的到后端了, 且待落库标记被清掉', async () => {
    const id = newPlaceholderConversation()
    useConversationStore.getState().addMessage({
      id: 'm1',
      role: 'user',
      content: '报销额度标准是多少',
      created_at: new Date().toISOString(),
    })

    await useConversationStore.getState().flushPendingTitle(id)

    expect(mockRename, '标题没有被发到后端 —— 刷新后就会打回"新对话"').toHaveBeenCalledWith(
      id,
      '报销额度标准是多少',
    )
    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.pendingTitle, '落库成功后没清标记 ⇒ 会重复 PATCH').toBeUndefined()
    expect(conv.title).toBe('报销额度标准是多少')
  })

  it('⭐ 落库失败 → 保留待落库标记(下轮再试), 且本地标题不变', async () => {
    const id = newPlaceholderConversation()
    useConversationStore.getState().addMessage({
      id: 'm1',
      role: 'user',
      content: '报销额度标准是多少',
      created_at: new Date().toISOString(),
    })

    mockRename.mockRejectedValueOnce(new Error('network down'))
    await useConversationStore.getState().flushPendingTitle(id)

    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.pendingTitle, '落库失败后把标记清了 ⇒ 这个标题永远丢').toBe('报销额度标准是多少')
    expect(conv.title).toBe('报销额度标准是多少')
  })

  it('⭐ 用户手动改过的标题不会被自动命名覆盖, 也不产生待落库标记', () => {
    const id = newPlaceholderConversation()
    useConversationStore.getState().rename(id, '我改过的名字')
    useConversationStore.getState().addMessage({
      id: 'm1',
      role: 'user',
      content: '随便问一句',
      created_at: new Date().toISOString(),
    })

    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.title).toBe('我改过的名字')
    expect(conv.pendingTitle, '用户改过的名不该被自动命名覆盖').toBeUndefined()
  })

  it('⭐ 没有待落库标题时, flush 是空操作(不发无谓的请求)', async () => {
    const id = newPlaceholderConversation()
    await useConversationStore.getState().flushPendingTitle(id)
    expect(mockRename).not.toHaveBeenCalled()
  })

  it('⭐ assistant 消息不触发自动命名', () => {
    const id = newPlaceholderConversation()
    useConversationStore.getState().addMessage({
      id: 'm1',
      role: 'assistant',
      content: '你好',
      created_at: new Date().toISOString(),
    })

    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.title).toBe('新对话')
    expect(conv.pendingTitle).toBeUndefined()
  })
})

describe('会话首次自动命名 · **接线**', () => {
  it('⭐ chat store 必须在拿到响应头之后落库(早一步就会 404)', async () => {
    // ⚠️ 这条是**接线**守卫: store 里的 flushPendingTitle 存在, 不等于有人调它。
    //   而"什么时候调"决定成败 —— 在 addMessage 里立刻调, 那时后端还没建
    //   这一行, PATCH 必然 404 ⇒ 标题照样丢(而且 rename() 吞异常, 看不出来)。
    const src = readFileSync(join(__dirname, '..', 'src', 'stores', 'chat.ts'), 'utf8')

    expect(
      src,
      'chat store 里没有 flushPendingTitle 的调用 —— 自动命名永远落不了库',
    ).toContain('flushPendingTitle')

    // ⭐ 位置也重要: 必须在拿到响应头(response.ok)之后, 而不是发请求之前。
    const okIdx = src.indexOf('if (!response.ok)')
    const flushIdx = src.indexOf('flushPendingTitle')
    expect(okIdx, '没找到 response.ok 的判据').toBeGreaterThan(-1)
    expect(flushIdx, '没找到 flushPendingTitle 的调用').toBeGreaterThan(-1)
    expect(
      flushIdx,
      'flushPendingTitle 在拿到响应头**之前**就调了 —— 那时后端还没建这条会话, PATCH 会 404',
    ).toBeGreaterThan(okIdx)
  })
})
