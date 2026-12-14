/**
 * conversationPinned.test.tsx — 会话置顶（2026-12-15）
 *
 * 守三件事：
 *   ① 置顶的会话排在最前；取消置顶后按 updated_at 顺序落回原位
 *   ② 置顶/取消置顶持久化（调用 PUT /conversations/{id}/pin；草稿先建行再置顶）
 *   ③ 界面：左栏内嵌会话列表按置顶优先排序，置顶徽标可见，
 *      自己的会话菜单有「置顶 / 取消置顶」（他人会话没有）
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import type { Conversation } from '../src/stores/conversation'

vi.mock('../src/api/chat', () => ({
  getConversations: vi.fn(),
  getConversation: vi.fn(async () => ({ messages: [] })),
  deleteConversation: vi.fn(async () => ({ deleted: true })),
  renameConversation: vi.fn(async () => ({ ok: true, id: 'x', title: 'x' })),
  pinConversation: vi.fn(async () => ({ ok: true, id: 'x', pinned: false })),
  createConversation: vi.fn(async () => ({ id: 'x', title: 'x', created_at: '' })),
}))

const {
  useConversationStore,
  sortPinnedFirst,
  reorderAfterPin,
  promoteConversation,
} = await import('../src/stores/conversation')
const { useAuthStore } = await import('../src/stores/auth')
const { pinConversation, createConversation } = await import('../src/api/chat')
const Sidebar = (await import('../src/components/Sidebar')).default

const mockedPin = pinConversation as unknown as ReturnType<typeof vi.fn>
const mockedCreate = createConversation as unknown as ReturnType<typeof vi.fn>

const MY_ID = 'u_me'

function conv(id: string, extra: Partial<Conversation> = {}): Conversation {
  return {
    id,
    title: id,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00',
    messages: [],
    ...extra,
  }
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  mockedPin.mockReset()
  mockedPin.mockResolvedValue({ ok: true, id: 'x', pinned: true })
  mockedCreate.mockReset()
  mockedCreate.mockResolvedValue({ id: 'x', title: 'x', created_at: '' })
  useAuthStore.setState({
    user: { id: MY_ID, username: 'me', roles: ['admin'], team_id: null },
    mustChangePassword: false,
    loading: false,
    error: null,
  })
  useConversationStore.setState({
    conversations: [],
    activeConversationId: null,
    total: 0,
    hasMore: false,
    loadingMore: false,
    searchQuery: '',
    mineCount: undefined,
    othersCount: undefined,
    pendingCount: undefined,
    pendingConversations: undefined,
    serverRowsServed: 0,
    deletedIds: [],
  })
})

// ============================================================
// 1. 纯函数：排序规则
// ============================================================

describe('置顶排序（纯函数）', () => {
  it('⭐ sortPinnedFirst: 置顶排前、其余保持相对顺序', () => {
    const out = sortPinnedFirst([conv('a'), conv('b', { pinned: true }), conv('c')])
    expect(out.map((c) => c.id)).toEqual(['b', 'a', 'c'])
  })

  it('⭐ reorderAfterPin(置顶): 提到列表最前', () => {
    const list = [
      conv('a', { updated_at: '2026-01-03T00:00:00' }),
      conv('b', { updated_at: '2026-01-01T00:00:00' }),
      conv('c', { updated_at: '2026-01-02T00:00:00' }),
    ]
    const out = reorderAfterPin(list, 'b', true)
    expect(out.map((c) => c.id)).toEqual(['b', 'a', 'c'])
    expect(out.find((c) => c.id === 'b')?.pinned).toBe(true)
  })

  it('⭐ reorderAfterPin(取消置顶): 按 updated_at DESC 落回原位（不永久置顶）', () => {
    const list = [
      conv('b', { pinned: true, updated_at: '2026-01-01T00:00:00' }),
      conv('a', { updated_at: '2026-01-03T00:00:00' }),
      conv('c', { updated_at: '2026-01-02T00:00:00' }),
    ]
    const out = reorderAfterPin(list, 'b', false)
    expect(out.map((c) => c.id)).toEqual(['a', 'c', 'b'])
    expect(out.find((c) => c.id === 'b')?.pinned).toBe(false)
  })

  it('promoteConversation: 置顶会话被更新 ⇒ 置顶区最前; 非置顶 ⇒ 排在置顶会话与草稿之后', () => {
    const list = [
      conv('p1', { pinned: true }),
      conv('p2', { pinned: true }),
      conv('draft', { local_draft: true }),
      conv('x'),
      conv('y'),
    ]
    expect(promoteConversation(list, 'p2').map((c) => c.id)).toEqual([
      'p2', 'p1', 'draft', 'x', 'y',
    ])
    expect(promoteConversation(list, 'y').map((c) => c.id)).toEqual([
      'p1', 'p2', 'draft', 'y', 'x',
    ])
  })
})

// ============================================================
// 2. store：置顶持久化
// ============================================================

describe('conversation store · 置顶持久化', () => {
  it('⭐⭐ setPinned(true) 乐观置顶并调用后端持久化', async () => {
    useConversationStore.setState({
      conversations: [
        conv('a', { updated_at: '2026-01-03T00:00:00' }),
        conv('b', { updated_at: '2026-01-01T00:00:00' }),
        conv('c', { updated_at: '2026-01-02T00:00:00' }),
      ],
      total: 3,
    })

    await useConversationStore.getState().setPinned('b', true)

    const state = useConversationStore.getState()
    expect(state.conversations.map((c) => c.id)).toEqual(['b', 'a', 'c'])
    expect(state.conversations[0].pinned).toBe(true)
    expect(mockedPin).toHaveBeenCalledWith('b', true)
  })

  it('⭐⭐ setPinned(false) 取消置顶并按 updated_at 落回原位', async () => {
    useConversationStore.setState({
      conversations: [
        conv('b', { pinned: true, updated_at: '2026-01-01T00:00:00' }),
        conv('a', { updated_at: '2026-01-03T00:00:00' }),
        conv('c', { updated_at: '2026-01-02T00:00:00' }),
      ],
      total: 3,
    })

    await useConversationStore.getState().setPinned('b', false)

    const state = useConversationStore.getState()
    expect(state.conversations.map((c) => c.id)).toEqual(['a', 'c', 'b'])
    expect(state.conversations.find((c) => c.id === 'b')?.pinned).toBe(false)
    expect(mockedPin).toHaveBeenCalledWith('b', false)
  })

  it('⭐⭐ 本地草稿还没落库: PUT 404 ⇒ 先建行再置顶（与 rename 同款兜底）', async () => {
    mockedPin
      .mockRejectedValueOnce(new Error('404'))
      .mockResolvedValueOnce({ ok: true, id: 'draft1', pinned: true })
    useConversationStore.setState({
      conversations: [conv('draft1', { title: '新对话', local_draft: true })],
      total: 1,
    })

    await useConversationStore.getState().setPinned('draft1', true)

    expect(mockedCreate).toHaveBeenCalledWith('新对话', 'draft1')
    expect(mockedPin).toHaveBeenNthCalledWith(2, 'draft1', true)
    const draft = useConversationStore.getState().conversations.find((c) => c.id === 'draft1')
    expect(draft?.pinned).toBe(true)
    expect(draft?.local_draft).toBeUndefined()
  })

  it('⭐ 新建会话（本地草稿）时置顶会话仍然排最前', () => {
    useConversationStore.setState({
      conversations: [conv('pinned1', { pinned: true }), conv('x')],
      total: 2,
    })
    const created = useConversationStore.getState().create()
    const ids = useConversationStore.getState().conversations.map((c) => c.id)
    expect(ids[0]).toBe('pinned1')
    expect(ids[1]).toBe(created.id)
  })
})

// ============================================================
// 3. 界面：左栏会话区域
// ============================================================

describe('Sidebar · 置顶在界面上生效', () => {
  it('⭐⭐ 置顶会话排在列表最前（即使 store 顺序未置顶在前）+ 显示置顶徽标', () => {
    const list = [
      conv('c1', { title: '普通会话', owner_id: MY_ID, owner_name: 'me' }),
      conv('c2', {
        title: '置顶会话',
        owner_id: MY_ID,
        owner_name: 'me',
        pinned: true,
      }),
    ]
    const { container } = render(
      <Sidebar
        conversations={list}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onPin={vi.fn()}
        onCreate={vi.fn()}
        embedded
      />,
    )
    const items = Array.from(container.querySelectorAll('.ant-conversations-item'))
    expect(items.length).toBe(2)
    expect(items[0].textContent).toContain('置顶会话')
    expect(items[1].textContent).toContain('普通会话')
    expect(screen.getByTestId('conversation-pin-badge')).toHaveAttribute('aria-label', '已置顶')
  })

  it('⭐⭐ 自己的会话菜单有「取消置顶」并回调 onPin(id, false)', async () => {
    const onPin = vi.fn()
    const list = [
      conv('c2', {
        title: '置顶会话',
        owner_id: MY_ID,
        owner_name: 'me',
        pinned: true,
      }),
    ]
    const { container } = render(
      <Sidebar
        conversations={list}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onPin={onPin}
        onCreate={vi.fn()}
        embedded
      />,
    )
    const trigger = container.querySelector('.ant-conversations-menu-icon')
    expect(trigger).toBeTruthy()
    fireEvent.click(trigger as Element)
    const item = await screen.findByRole('menuitem', { name: /取消置顶/ })
    fireEvent.click(item)
    expect(onPin).toHaveBeenCalledWith('c2', false)
  })

  it('⭐ 未置顶会话菜单显示「置顶」并回调 onPin(id, true)', async () => {
    const onPin = vi.fn()
    const list = [conv('c1', { title: '普通会话', owner_id: MY_ID, owner_name: 'me' })]
    const { container } = render(
      <Sidebar
        conversations={list}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onPin={onPin}
        onCreate={vi.fn()}
        embedded
      />,
    )
    const trigger = container.querySelector('.ant-conversations-menu-icon')
    fireEvent.click(trigger as Element)
    const item = await screen.findByRole('menuitem', { name: /(^|\s)置顶$/ })
    fireEvent.click(item)
    expect(onPin).toHaveBeenCalledWith('c1', true)
  })

  it('⭐ 他人会话的菜单不出现置顶项', async () => {
    const onPin = vi.fn()
    const list = [
      conv('other1', {
        title: '别人的会话',
        owner_id: 'u_other',
        owner_name: 'other',
      }),
    ]
    const { container } = render(
      <Sidebar
        conversations={list}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onPin={onPin}
        onCreate={vi.fn()}
        embedded
      />,
    )
    const trigger = container.querySelector('.ant-conversations-menu-icon')
    fireEvent.click(trigger as Element)
    await screen.findByRole('menuitem', { name: /重命名/ })
    expect(screen.queryByRole('menuitem', { name: /置顶/ })).toBeNull()
  })
})
