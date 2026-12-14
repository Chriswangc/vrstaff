/**
 * pendingBanner.test.tsx — 8-I 守卫: 挂起追问的横幅必须**说真话**, 而且**跳得到**
 *
 * ⭐⭐⭐ 这条守卫守的是 8-I 探针实测到的真缺陷:
 *
 *   侧栏顶部横幅写「有 N 个对话在等你补充信息」⇒ 用户读作**全部**等他补充的对话。
 *   而挂起追问的会话**可能排在第一页之外**(列表按 updated_at DESC, 分页上限 50)
 *   ⇒ 前端只数**已加载的那一页** ⇒ 横幅**整个不渲染**
 *   ⇒ 那条对话从此"半死不活" —— 而这个横幅存在的理由正是让它可见。
 *
 *   实测(backend/tests/zzprobe_pending.py):
 *     第一页 50 行里 pending=True 的有 **0** 条; 挂起那条在第二页;
 *     响应顶层**没有任何** pending 聚合字段 ⇒ 前端无从知道。
 *
 * ⭐⭐⭐ 第二个面: 光补"数量"**修不好** —— 「去补充」会跳到**空白**:
 *   `fetchMessages` 找不到那行就 `return` ⇒ 正文永远不拉;
 *   `activeMessages` 也找不到那行 ⇒ ChatWindow 渲染空数组。
 *   ⇒ 必须同时让目标会话**可被载入**。
 *
 * ⭐ 判据落在**界面上的文字**与**真实交互**上(不是"store 里有没有那个字段"):
 *   字段存对了但界面没用它 ⇒ 守卫要能红。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, cleanup, fireEvent } from '@testing-library/react'

vi.mock('../src/api/chat', () => ({
  getConversations: vi.fn(),
  getConversation: vi.fn(async () => ({ messages: [] })),
  deleteConversation: vi.fn(async () => ({ deleted: true })),
  renameConversation: vi.fn(async () => ({ ok: true })),
  pinConversation: vi.fn(async () => ({ ok: true, id: 'x', pinned: false })),
  createConversation: vi.fn(async () => ({ id: 'x', title: 'x', created_at: '' })),
}))

const { useConversationStore } = await import('../src/stores/conversation')
const { useAuthStore } = await import('../src/stores/auth')
const { getConversations, getConversation } = await import('../src/api/chat')
const Sidebar = (await import('../src/components/Sidebar')).default

const mockedGet = getConversations as unknown as ReturnType<typeof vi.fn>
const mockedGetOne = getConversation as unknown as ReturnType<typeof vi.fn>

const MY_ID = 'u_me'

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
    conversations: [],
    activeConversationId: null,
    total: 0,
    hasMore: false,
    loadingMore: false,
    mineCount: undefined,
    othersCount: undefined,
    pendingCount: undefined,
    pendingConversations: undefined,
    serverRowsServed: undefined,
  })
  mockedGet.mockReset()
  mockedGetOne.mockReset()
  mockedGetOne.mockResolvedValue({ messages: [{ id: 'm1', role: 'user', content: '补充' }] })
})

/** 造一页服务端数据: n 行, 全是自己的, **没有一行是挂起的**。 */
function pageWithoutPending(n: number, total: number, extra: Record<string, unknown> = {}) {
  return {
    conversations: Array.from({ length: n }, (_, i) => ({
      id: `c_${i}`,
      title: `会话${i}`,
      created_at: '2026-01-01T00:00:00',
      updated_at: '2026-01-01T00:00:00',
      message_count: 0,
      pending_interrupt: false,
      owner_id: MY_ID,
      owner_name: 'me',
    })),
    total,
    ...extra,
  }
}

/** 后端给的挂起摘要(排在第一页之外的那条)。 */
const PENDING_SUMMARY = {
  id: 'pending_beyond_page1',
  title: '等你补充的对话',
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
  message_count: 2,
  pending_interrupt: true,
  owner_id: MY_ID,
}

/** 渲染侧栏, 返回横幅元素(找不到返回 null)。 */
function renderBanner(onSelect = vi.fn()) {
  const { container } = render(
    <Sidebar
      conversations={useConversationStore.getState().conversations}
      activeId={null}
      onSelect={onSelect}
      onDelete={vi.fn()}
      onRename={vi.fn()}
      onCreate={vi.fn()}
    />,
  )
  const el = container.querySelector('[data-testid="conversation-pending-banner"]')
  return { el, onSelect }
}

// ============================================================
// 1. 界面: 挂起会话在第一页之外时, 横幅**必须出现**
// ============================================================

describe('Sidebar · 挂起追问横幅必须说真话 (8-I)', () => {
  it('⭐⭐⭐ 挂起会话排在**第一页之外**时, 横幅**仍然出现**(旧实现整个不渲染)', async () => {
    // ⚠️ 关键夹具: 第一页 50 行里**一条挂起的都没有**, 挂起那条在第二页
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 51, {
        mine_count: 51,
        others_count: 0,
        pending_count: 1,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()

    // 前置校验: 已加载的这一页里确实**没有**挂起会话 ⇒ 旧实现必然不显示横幅
    expect(
      useConversationStore.getState().conversations.filter((c) => c.pending_interrupt),
    ).toHaveLength(0)

    const { el } = renderBanner()
    expect(el, '挂起会话在第一页之外时, 横幅整个不出现了 —— 用户不知道有对话在等他').not.toBeNull()
  })

  it('⭐⭐ 横幅写的条数是**真总数**(不是已加载页里数出来的)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 53, {
        mine_count: 53,
        others_count: 0,
        pending_count: 3,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()

    const { el } = renderBanner()
    expect(el?.textContent || '').toContain('3')
    expect(el?.textContent || '').not.toContain('NaN')
  })

  it('⭐⭐ 后端没给 pending_count 时退回旧口径(数已加载的那一页), 不崩不显 NaN', async () => {
    // ⚠️ 前端先升、后端没升的窗口期 ⇒ pending_count / pending_conversations 都是 undefined
    mockedGet.mockResolvedValue({
      ...pageWithoutPending(3, 3),
      conversations: [
        {
          id: 'c_pending',
          title: '挂起的',
          created_at: '2026-01-01T00:00:00',
          updated_at: '2026-01-01T00:00:00',
          message_count: 0,
          pending_interrupt: true,
          owner_id: MY_ID,
        },
      ],
    })
    await useConversationStore.getState().loadFromServer()

    const { el } = renderBanner()
    expect(el, '旧口径下, 已加载页里有挂起会话 ⇒ 横幅应当出现').not.toBeNull()
    expect(el?.textContent || '').toContain('1')
    expect(el?.textContent || '').not.toContain('NaN')
  })

  it('⭐⭐ 没有挂起时**不显示**横幅(不能凭空挂一条)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(3, 3, { mine_count: 3, others_count: 0, pending_count: 0 }),
    )
    await useConversationStore.getState().loadFromServer()

    const { el } = renderBanner()
    expect(el).toBeNull()
  })

  it('⭐⭐⭐ 「去补充」跳的是**后端摘要那条**(不在已加载列表里的那条)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 51, {
        mine_count: 51,
        others_count: 0,
        pending_count: 1,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()

    const { el, onSelect } = renderBanner()
    fireEvent.click(el as Element)
    expect(onSelect).toHaveBeenCalledWith('pending_beyond_page1')
  })
})

// ============================================================
// 2. store: 列表外的会话必须**可被载入**(否则跳过去是空白)
// ============================================================

describe('conversation store · 列表外的挂起会话必须跳得到 (8-I)', () => {
  it('⭐⭐⭐ setActive 到**列表外**的会话时把它**补进列表**(否则 fetchMessages 直接 return)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 51, {
        mine_count: 51,
        others_count: 0,
        pending_count: 1,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()

    useConversationStore.getState().setActive('pending_beyond_page1')

    const list = useConversationStore.getState().conversations
    expect(
      list.some((c) => c.id === 'pending_beyond_page1'),
      '目标会话没被补进列表 ⇒ fetchMessages 会 early-return ⇒ 跳过去是空白',
    ).toBe(true)
    expect(useConversationStore.getState().activeConversationId).toBe('pending_beyond_page1')

    // ⭐ 补进去之后正文**要能拉到**(这才是"不空白"的实质)
    await useConversationStore.getState().fetchMessages('pending_beyond_page1')
    expect(mockedGetOne).toHaveBeenCalledWith('pending_beyond_page1')
    const conv = useConversationStore
      .getState()
      .conversations.find((c) => c.id === 'pending_beyond_page1')
    expect(conv?.messages.length, '补进去的那行必须能载入正文').toBeGreaterThan(0)
  })

  it('⭐⭐ 已经在列表里的会话**不重复补**(不能多出一行)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(3, 3, { mine_count: 3, others_count: 0, pending_count: 0 }),
    )
    await useConversationStore.getState().loadFromServer()
    const before = useConversationStore.getState().conversations.length

    useConversationStore.getState().setActive('c_1')

    expect(useConversationStore.getState().conversations.length).toBe(before)
  })

  it('⭐⭐⭐ 补行之后, 服务器行数游标**不能跟着涨**(涨了翻页就会跳过一条)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 51, {
        mine_count: 51,
        others_count: 0,
        pending_count: 1,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()
    expect(useConversationStore.getState().serverRowsServed).toBe(50)

    useConversationStore.getState().setActive('pending_beyond_page1')

    expect(
      useConversationStore.getState().serverRowsServed,
      '补进去的那行不是列表接口给的 ⇒ 游标不能跟着涨(涨了 offset 就多 1 ⇒ 中间那条被静默跳过)',
    ).toBe(50)
  })

  it('⭐⭐ loadFromServer 存取 pendingCount / pendingConversations', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 51, {
        mine_count: 51,
        others_count: 0,
        pending_count: 2,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()

    const s = useConversationStore.getState()
    expect(s.pendingCount).toBe(2)
    expect(s.pendingConversations?.[0]?.id).toBe('pending_beyond_page1')
  })

  it('⭐⭐ 后端没给这两个字段时存 undefined(前端退回旧口径)', async () => {
    mockedGet.mockResolvedValue(pageWithoutPending(3, 3))
    await useConversationStore.getState().loadFromServer()

    const s = useConversationStore.getState()
    expect(s.pendingCount).toBeUndefined()
    expect(s.pendingConversations).toBeUndefined()
  })

  it('⭐⭐ 空列表时 pendingCount 也要清(不能留着上一轮的横幅)', async () => {
    mockedGet.mockResolvedValue({
      conversations: [],
      total: 0,
      mine_count: 0,
      others_count: 0,
      pending_count: 4,
      pending_conversations: [PENDING_SUMMARY],
    })
    await useConversationStore.getState().loadFromServer()

    expect(useConversationStore.getState().pendingCount).toBeUndefined()
    expect(useConversationStore.getState().pendingConversations).toBeUndefined()
  })

  it('⭐⭐⭐ 补行之后, 底部「已加载 X / Y」的 X **要算上补进去的那条**(它确实在界面上)', async () => {
    mockedGet.mockResolvedValue(
      pageWithoutPending(50, 51, {
        mine_count: 51,
        others_count: 0,
        pending_count: 1,
        pending_conversations: [PENDING_SUMMARY],
      }),
    )
    await useConversationStore.getState().loadFromServer()

    // 补一行 ⇒ conversations.length 变成 51
    useConversationStore.getState().setActive('pending_beyond_page1')
    expect(useConversationStore.getState().conversations.length).toBe(51)

    const { container } = render(
      <Sidebar
        conversations={useConversationStore.getState().conversations}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onCreate={vi.fn()}
      />,
    )
    const hint = container.querySelector('[data-testid="conversation-pagination-hint"]')
    expect(hint, '还有更多时必须有提示').not.toBeNull()
    // ⭐ "已加载 X" = **界面上真的有几条**: 补进去的那条**确实显示在侧栏里**
    //   ⇒ 写 51 才是真话; 写 50 ⇒ 用户看到 51 条却被告知"已加载 50" ⇒ 又一处不符。
    expect(
      hint?.textContent || '',
      '补进去的那条确实在界面上 ⇒ "已加载"必须算它(写 50 才是谎报)',
    ).toContain('已加载 51 /')
  })

  it('⭐⭐⭐ 补行之后翻页**不能跳过任何一条**(offset 用服务器行数, 不是数组长度)', async () => {
    // ⭐ 忠实的服务端: 共 52 条, 按 offset 切片。
    //   第 51 条(c_50)是**夹具刻意留的**; 第 52 条是挂起那条(在第一页之外)。
    // ⚠️ 关键: mock 必须**按 offset 切片**(不能无视 offset 恒返回同一页)
    //   ⇒ 否则"offset 多 1"这个缺陷**在效果上不可见**(假绿)。
    const ALL_ROWS = Array.from({ length: 52 }, (_, i) => ({
      id: i === 51 ? 'pending_beyond_page1' : `c_${i}`,
      title: i === 51 ? '等你补充的对话' : `会话${i}`,
      created_at: '2026-01-01T00:00:00',
      updated_at: '2026-01-01T00:00:00',
      message_count: 0,
      pending_interrupt: i === 51,
      owner_id: MY_ID,
      owner_name: 'me',
    }))
    mockedGet.mockImplementation(async (limit: number, offset: number) => ({
      conversations: ALL_ROWS.slice(offset, offset + limit),
      total: 52,
      mine_count: 52,
      others_count: 0,
      pending_count: 1,
      pending_conversations: [PENDING_SUMMARY],
    }))

    await useConversationStore.getState().loadFromServer()
    expect(useConversationStore.getState().conversations.length).toBe(50)

    // 挂起那条在第一页之外 ⇒ setActive 把它**补进列表** ⇒ 数组长度变成 51
    useConversationStore.getState().setActive('pending_beyond_page1')
    expect(useConversationStore.getState().conversations.length).toBe(51)

    await useConversationStore.getState().loadMore()

    const ids = useConversationStore.getState().conversations.map((c) => c.id)
    expect(ids, 'c_50 被静默跳过了 —— 用户永远看不到这条会话').toContain('c_50')
    // 游标口径: 翻页请求的 offset 必须是**服务器给的行数**(50), 不是数组长度(51)
    // ⚠️ 8-K: 第三个参数是**搜索词**(空 = 不搜索) ⇒ 断言跟着签名走(属性没变)。
    expect(mockedGet).toHaveBeenLastCalledWith(50, 50, '')
  })
})
