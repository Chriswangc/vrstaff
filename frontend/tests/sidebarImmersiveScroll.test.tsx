/**
 * sidebarImmersiveScroll.test.tsx — AI 工作台内会话列表的滚动加载
 *
 * M05 把会话列表从全局左栏移回 AI 页面内部，列表重新承担自己的滚动容器；
 * 触底必须触发下一页，否则第 51 条起永远加载不到。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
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

const { useConversationStore } = await import('../src/stores/conversation')
const { useAuthStore } = await import('../src/stores/auth')
const Sidebar = (await import('../src/components/Sidebar')).default

const conv: Conversation = {
  id: 'c1',
  title: '会话一',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
  owner_id: 'u_me',
  owner_name: 'me',
  messages: [],
}

beforeEach(() => {
  vi.clearAllMocks()
  useAuthStore.setState({
    user: { id: 'u_me', username: 'me', roles: ['admin'], team_id: null },
    mustChangePassword: false,
  })
  useConversationStore.setState({
    conversations: [conv],
    activeConversationId: null,
    total: 1,
    hasMore: true,
    loadingMore: false,
    searchQuery: '',
    mineCount: 1,
    othersCount: 0,
    pendingCount: 0,
    pendingConversations: [],
    serverRowsServed: 1,
    deletedIds: [],
  })
})

afterEach(() => cleanup())

describe('Sidebar · 页面内独立滚动', () => {
  it('滚到列表自身触底附近才触发 loadMore', () => {
    const loadMore = vi.fn(async () => {})
    useConversationStore.setState({ loadMore })
    const { container } = render(
      <Sidebar
        conversations={[conv]}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onPin={vi.fn()}
        onCreate={vi.fn()}
      />,
    )
    const list = container.querySelector('.chat-side-scroll-list') as HTMLElement
    expect(list).toBeTruthy()
    Object.defineProperty(list, 'scrollHeight', { value: 2000, configurable: true })
    Object.defineProperty(list, 'clientHeight', { value: 600, configurable: true })

    list.scrollTop = 0
    fireEvent.scroll(list)
    expect(loadMore).not.toHaveBeenCalled()

    list.scrollTop = 1250
    fireEvent.scroll(list)
    expect(loadMore).toHaveBeenCalledTimes(1)
  })

  it('列表位于 AI 页面内部，独立面板仍可访问', () => {
    render(
      <Sidebar
        conversations={[conv]}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onCreate={vi.fn()}
      />,
    )
    expect(screen.getByTestId('sidebar-panel')).toBeTruthy()
  })
})
