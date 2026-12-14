/**
 * sidebarImmersiveScroll.test.tsx — 会话区域沉浸式滚动（2026-12-15）
 *
 * 会话列表内嵌到左栏后不再自成滚动面板（overflow: visible、无 max-height），
 * 实际滚动由左栏主体 `.module-rail-body` 承担 ⇒ 滚动加载更多的监听必须
 * 挂在 `.module-rail-body` 上，否则第 51 条起永远够不到（"向下滚动加载更多"
 * 静默失效）。这里守住监听落点与触底阈值。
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

const { useConversationStore } = await import('../src/stores/conversation')
const { useAuthStore } = await import('../src/stores/auth')
const Sidebar = (await import('../src/components/Sidebar')).default

const MY_ID = 'u_me'

const conv: Conversation = {
  id: 'c1',
  title: '会话一',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
  owner_id: MY_ID,
  owner_name: 'me',
  messages: [],
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  useAuthStore.setState({
    user: { id: MY_ID, username: 'me', roles: ['admin'], team_id: null },
    mustChangePassword: false,
    loading: false,
    error: null,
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

function setScrollBox(el: HTMLElement, scrollHeight: number, clientHeight: number) {
  let scrollTop = 0
  Object.defineProperty(el, 'scrollHeight', { value: scrollHeight, configurable: true })
  Object.defineProperty(el, 'clientHeight', { value: clientHeight, configurable: true })
  Object.defineProperty(el, 'scrollTop', {
    get: () => scrollTop,
    set: (v: number) => {
      scrollTop = v
    },
    configurable: true,
  })
  return el
}

describe('Sidebar · 内嵌态滚动加载监听左栏主体', () => {
  it('⭐⭐ 滚到 .module-rail-body 触底附近 → 触发 loadMore（而不是等列表自身滚动）', () => {
    const loadMore = vi.fn(async () => {})
    useConversationStore.setState({ loadMore })

    render(
      <div className="module-rail-body" data-testid="rail-body">
        <Sidebar
          conversations={[conv]}
          activeId={null}
          onSelect={vi.fn()}
          onDelete={vi.fn()}
          onRename={vi.fn()}
          onPin={vi.fn()}
          onCreate={vi.fn()}
          embedded
        />
      </div>,
    )
    const railBody = setScrollBox(screen.getByTestId('rail-body'), 2000, 600)

    // 离底部还很远（scrollTop=0 / 缺口 1400 > 200）→ 不触发
    railBody.scrollTop = 0
    fireEvent.scroll(railBody)
    expect(loadMore).not.toHaveBeenCalled()

    // 滚到距离底部 < 200px → 触发一次
    railBody.scrollTop = 1250
    fireEvent.scroll(railBody)
    expect(loadMore).toHaveBeenCalledTimes(1)
  })

  it('⭐ 独立形态没有 .module-rail-body 祖先时回退到列表自身监听（不报错）', () => {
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
    Object.defineProperty(list, 'scrollHeight', { value: 1000, configurable: true })
    Object.defineProperty(list, 'clientHeight', { value: 500, configurable: true })
    Object.defineProperty(list, 'scrollTop', { value: 400, configurable: true })
    fireEvent.scroll(list)
    expect(loadMore).toHaveBeenCalledTimes(1)
  })
})
