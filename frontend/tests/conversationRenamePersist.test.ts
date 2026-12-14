/**
 * ============================================================
 * conversationRenamePersist.test.ts — 改名必须**真的落库**
 * ============================================================
 *
 * ⭐ 守的是 2026-10-29 浏览器级回归抓到的真实缺陷:
 *   「新建会话」是**本地草稿** —— 前端自己生成 id, 后端要等第一条消息走完
 *   才 ensure 出这一行。于是:
 *     新建会话 → 改个名字 → 刷新 ⇒ **名字和会话一起没了**
 *   根因: 改名走 PUT /conversations/{id}/title, 而那一行此刻根本不存在
 *   (404), 而 store 的 rename() 把异常吞掉 ⇒ 界面上的"改名成功"只是
 *   本地乐观更新给的假象, 没有任何异常提示。
 *
 * ⭐ 修法与契约:
 *   改名失败 ⇒ 改成"先把这条草稿建出来"(带本地 id), 名字才有落点。
 *   ⚠️ 已落库的会话**不许**走创建路径(否则会重复建一条)。
 *
 * ⚠️ 断言守的是**效果**(后端真的有了这条会话, 且标题正确),
 *   不是"调了哪个函数" —— 换一种实现方式也不该让守卫变红。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { useConversationStore } from '../src/stores/conversation'

vi.mock('../src/api/chat', () => ({
  getConversations: vi.fn(async () => ({ conversations: [], total: 0 })),
  getConversation: vi.fn(async () => ({ id: 'x', title: 'x', created_at: '' })),
  deleteConversation: vi.fn(async () => ({ ok: true })),
  renameConversation: vi.fn(async () => ({ ok: true, id: 'x', title: 'x' })),
  pinConversation: vi.fn(async () => ({ ok: true, id: 'x', pinned: false })),
  createConversation: vi.fn(async () => ({ id: 'x', title: 'x', created_at: '' })),
}))

import { renameConversation, createConversation } from '../src/api/chat'

const mockRename = vi.mocked(renameConversation)
const mockCreate = vi.mocked(createConversation)

beforeEach(() => {
  useConversationStore.setState({ conversations: [], activeConversationId: null })
  mockRename.mockReset()
  mockCreate.mockReset()
})

/** 建一个本地草稿会话 (与 UI 的「新建会话」一致: 只在本地)。 */
function newDraft() {
  useConversationStore.getState().create()
  return useConversationStore.getState().activeConversationId!
}

describe('会话改名 · 落库契约', () => {
  it('⭐⭐ 会话还没落库时改名 → 先把它建出来(名字才有落点)', async () => {
    const id = newDraft()
    // 后端还没有这一行 ⇒ 改名 404
    mockRename.mockRejectedValueOnce(new Error('对话不存在'))

    await useConversationStore.getState().rename(id, '差旅报销口径')

    // ⭐ 第二个独立来源: 后端**真的**有了这条会话, 而且标题就是用户起的那个
    expect(mockCreate, '草稿会话没被建出来 ⇒ 改的名字永远落不了库').toHaveBeenCalledWith(
      '差旅报销口径',
      id,
    )
    const call = mockCreate.mock.calls[0]
    expect(call[1], '创建时没带上本地 id ⇒ 后端建出来的是另一条会话').toBe(id)
  })

  it('⭐ 会话已落库时改名 → 只改标题, 不重复创建', async () => {
    const id = newDraft()
    mockRename.mockResolvedValueOnce({ ok: true, id, title: '差旅报销口径' })

    await useConversationStore.getState().rename(id, '差旅报销口径')

    expect(mockRename).toHaveBeenCalledWith(id, '差旅报销口径')
    expect(mockCreate, '已落库的会话被重复创建了一条').not.toHaveBeenCalled()
  })

  it('⭐ 改名后本地标题**立即**更新(不等后端往返)', async () => {
    const id = newDraft()
    let resolveRename: (v: any) => void = () => {}
    mockRename.mockImplementationOnce(
      () => new Promise((res) => { resolveRename = res }) as any,
    )

    const p = useConversationStore.getState().rename(id, '差旅报销口径')
    // ⚠️ 后端还没回话, 本地**已经**是新名字了
    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.title, '改名要等一个往返才生效 ⇒ 界面反馈迟钝').toBe('差旅报销口径')

    resolveRename({ ok: true, id, title: '差旅报销口径' })
    await p
  })

  it('⭐ 改名时清掉"待落库的自动命名"标记(用户起的名是权威)', async () => {
    const id = newDraft()
    useConversationStore.getState().addMessage({
      id: 'm1',
      role: 'user',
      content: '报销额度标准是多少',
      created_at: new Date().toISOString(),
    })
    expect(
      useConversationStore.getState().conversations.find((c) => c.id === id)!.pendingTitle,
    ).toBeTruthy()

    await useConversationStore.getState().rename(id, '我改过的名字')

    const conv = useConversationStore.getState().conversations.find((c) => c.id === id)!
    expect(conv.pendingTitle, '用户改过的名不该再被自动命名接管').toBeUndefined()
    expect(conv.title).toBe('我改过的名字')
  })
})
