/**
 * sidebarGroupCount.test.tsx — 8-H 守卫: 侧栏分组括号里的数字必须**说真话**
 *
 * ⭐⭐⭐ 这条守卫守的是 8-H 实测到的真缺陷:
 *
 *   侧栏标题写「我的会话 (N)」⇒ 用户读作**我名下有多少条会话**。
 *   而旧写法 `filtered.filter(isOwn).length` 算的是「**已加载的那一页**」
 *   ⇒ 用户有 71 条会话时侧栏写 (50) ⇒ **显示与实际不符**。
 *
 *   ⚠️ 而且前端**自己算不出来**:
 *     · admin 的 `total` 是**全部可见行数**(含别人的), 不是"我的";
 *     · 普通用户的 `total` 只算严格自己的, 而产品口径是「缺省即自己」。
 *   ⇒ 只能让后端给按归属分组的 total(mine_count / others_count)。
 *
 * ⭐ 判据落在**界面上的文字**上(不是"store 里有没有那个字段"):
 *   字段存对了但界面没用它 ⇒ 守卫要能红。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, cleanup } from '@testing-library/react'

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
const { getConversations, renameConversation, createConversation } = await import(
  '../src/api/chat'
)
const Sidebar = (await import('../src/components/Sidebar')).default

const mockedGet = getConversations as unknown as ReturnType<typeof vi.fn>
const mockedRename = renameConversation as unknown as ReturnType<typeof vi.fn>
const mockedCreate = createConversation as unknown as ReturnType<typeof vi.fn>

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
  })
  mockedGet.mockReset()
})

/** 造一页服务端数据(全部是自己的)。 */
function page(n: number, total: number, extra: Record<string, unknown> = {}) {
  return {
    conversations: Array.from({ length: n }, (_, i) => ({
      id: `c_${i}`,
      title: `会话${i}`,
      created_at: '2026-01-01T00:00:00',
      updated_at: '2026-01-01T00:00:00',
      message_count: 0,
      owner_id: MY_ID,
      owner_name: 'me',
    })),
    total,
    ...extra,
  }
}

/** 渲染侧栏并取回所有分组标题的文字。 */
function renderSidebar() {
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
  return Array.from(container.querySelectorAll('.conv-group-title')).map(
    (el) => (el.textContent || '').trim(),
  )
}

// ============================================================
// 1. 界面: 标题写的是**总数**, 不是已加载的那一页
// ============================================================

describe('Sidebar · 分组计数必须说真话 (8-H)', () => {
  it('⭐⭐ 标题显示后端给的**总条数**, 而不是已加载页的条数', async () => {
    // 已加载 50 条, 但后端说我名下有 61 条
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()

    const titles = renderSidebar()
    expect(titles.join(' | ')).toContain('我的会话 (61)')
    expect(titles.join(' | ')).not.toContain('我的会话 (50)')
  })

  it('⭐⭐ 后端没给计数时退回旧口径(不崩、不显示 NaN)', async () => {
    // ⚠️ 前端单独升级、后端没升的窗口期 ⇒ mine_count 是 undefined
    mockedGet.mockResolvedValue(page(3, 3))
    await useConversationStore.getState().loadFromServer()

    const titles = renderSidebar()
    expect(titles.join(' | ')).toContain('我的会话 (3)')
    expect(titles.join(' | ')).not.toContain('NaN')
  })

  it('⭐⭐ 本地草稿(后端还没这一行)必须被计入', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()
    // 用户点「新建会话」⇒ 本地草稿, 后端还不知道它
    useConversationStore.getState().create('新会话')

    const titles = renderSidebar()
    expect(titles.join(' | ')).toContain('我的会话 (62)')
  })

  it('⭐ 他人分组用后端给的数(不是已加载页里数出来的)', async () => {
    // ⚠️ 已加载的这一页里有 2 条别人的, 但后端说我名下 61 + 别人 10 条
    //   ⇒ 分组标题必须写 (10), 而不是 (2)
    mockedGet.mockResolvedValue({
      conversations: [
        ...page(48, 71).conversations,
        { ...page(1, 71).conversations[0], id: 'other_1', owner_id: 'u_other' },
        { ...page(1, 71).conversations[0], id: 'other_2', owner_id: 'u_other' },
      ],
      total: 71,
      mine_count: 61,
      others_count: 10,
    })
    await useConversationStore.getState().loadFromServer()

    const titles = renderSidebar()
    expect(titles.join(' | ')).toContain('其他用户 (10)')
    expect(titles.join(' | ')).not.toContain('其他用户 (2)')
  })

  it('⭐⭐ 搜索时写的是**命中数**, 不是总数(命中数由**后端**给)', async () => {
    // ⭐⭐ 8-K: 搜索改成**服务端**之后, 命中数是**后端给的**(它按 q 过滤后重算)
    //   ⇒ mock 必须**按 q 返回不同形状**: 带 q ⇒ 只给命中行 + 命中计数。
    //   ⚠️ 旧写法(前端自己数"已加载页里"的命中行)已作废 ——
    //     那等于把范围缩回一页 ⇒ 正是 8-K 要修的那个缺陷。
    const unfiltered = {
      conversations: [
        ...page(48, 61).conversations,
      ],
      total: 61,
      mine_count: 61,
      others_count: 0,
    }
    mockedGet.mockImplementation(async (_limit: number, _offset: number, q = '') => {
      if (q.trim()) {
        return {
          conversations: [
            { ...page(1, 61).conversations[0], id: 'hit_1', title: '报销流程咨询' },
            { ...page(1, 61).conversations[0], id: 'hit_2', title: '报销标准说明' },
          ],
          total: 2,
          mine_count: 2,
          others_count: 0,
        }
      }
      return unfiltered
    })
    await useConversationStore.getState().loadFromServer()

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
    const search = container.querySelector('input') as HTMLInputElement
    expect(search).toBeTruthy()
    const { fireEvent } = await import('@testing-library/react')
    fireEvent.change(search, { target: { value: '报销' } })

    // ⭐ 8-K: 搜索是**服务端**的 ⇒ 有防抖 ⇒ 要等它落地。
    const { waitFor } = await import('@testing-library/react')
    await waitFor(
      () => {
        const titles = Array.from(container.querySelectorAll('.conv-group-title')).map(
          (el) => (el.textContent || '').trim(),
        )
        expect(titles.join(' | ')).toContain('我的会话 (2)')
      },
      { timeout: 3000 },
    )
    // ⭐ 搜索中**不能**写总数(61) —— 那是"我一共有多少条", 不是"命中几条"
    const titles2 = Array.from(container.querySelectorAll('.conv-group-title')).map(
      (el) => (el.textContent || '').trim(),
    )
    expect(titles2.join(' | ')).not.toContain('我的会话 (61)')
  })

  it('⭐⭐ 「还有更多」必须说出口(不能静默地把用户截断在第一页)', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()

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
    expect(hint, '还有更多会话时侧栏没有提示 —— 用户不知道自己被截断了').toBeTruthy()
    expect(hint!.textContent || '').toMatch(/滚动|更多/)
  })
})

// ============================================================
// 2. store: 计数要真的存下来, 草稿标记要真的落/清
// ============================================================

describe('conversation store · 按归属分组的计数 (8-H)', () => {
  it('⭐ loadFromServer 存下 mine_count / others_count', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()

    const s = useConversationStore.getState()
    expect(s.mineCount).toBe(61)
    expect(s.othersCount).toBe(10)
  })

  it('⭐ 后端没给这两个字段时存 undefined(前端退回旧口径)', async () => {
    mockedGet.mockResolvedValue(page(3, 3))
    await useConversationStore.getState().loadFromServer()

    expect(useConversationStore.getState().mineCount).toBeUndefined()
    expect(useConversationStore.getState().othersCount).toBeUndefined()
  })

  it('⭐⭐ 新建的会话是「本地草稿」(后端还没这一行)', () => {
    const conv = useConversationStore.getState().create('新会话')
    expect(conv.local_draft).toBe(true)
    expect(
      useConversationStore.getState().conversations.find((c) => c.id === conv.id)?.local_draft,
    ).toBe(true)
  })

  it('⭐⭐⭐ 落库成功后草稿标记必须清掉(否则会被数两遍)', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()
    const conv = useConversationStore.getState().create('新会话')

    // 改名 ⇒ PUT 成功(后端本来就有这行) ⇒ 落库信号
    mockedRename.mockResolvedValue({ ok: true })
    await useConversationStore.getState().rename(conv.id, '新名字')

    expect(
      useConversationStore.getState().conversations.find((c) => c.id === conv.id)?.local_draft,
    ).toBeFalsy()
  })

  it('⭐⭐ rename 的 fallback POST 成功 ⇒ 草稿标记也要清', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()
    const conv = useConversationStore.getState().create('新会话')

    // PUT 404(草稿还没落库) ⇒ 走 fallback POST
    mockedRename.mockRejectedValue(new Error('404'))
    mockedCreate.mockResolvedValue({ id: conv.id, title: 'x', created_at: '' })
    await useConversationStore.getState().rename(conv.id, '新名字')

    expect(
      useConversationStore.getState().conversations.find((c) => c.id === conv.id)?.local_draft,
    ).toBeFalsy()
  })

  it('⭐ 落库失败时草稿标记**保留**(会话确实还没进后端)', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()
    const conv = useConversationStore.getState().create('新会话')

    mockedRename.mockRejectedValue(new Error('network down'))
    mockedCreate.mockRejectedValue(new Error('network down'))
    await useConversationStore.getState().rename(conv.id, '新名字')

    expect(
      useConversationStore.getState().conversations.find((c) => c.id === conv.id)?.local_draft,
    ).toBe(true)
  })
})

// ============================================================
// 3.5 store: 草稿落库后, 缓存的 mine_count 必须跟着 +1
// ============================================================

describe('conversation store · 草稿落库后计数不能陈旧 (8-H)', () => {
  it('⭐⭐⭐ 草稿落库 ⇒ 后端已经把它算进去了 ⇒ 缓存的 mine_count 必须 +1', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()
    const conv = useConversationStore.getState().create('新会话')

    // 草稿还没落库 ⇒ PUT 404 ⇒ 走 fallback POST ⇒ 这一刻**后端多了这一行**
    mockedRename.mockRejectedValue(new Error('404'))
    mockedCreate.mockResolvedValue({ id: conv.id, title: 'x', created_at: '' })
    await useConversationStore.getState().rename(conv.id, '新名字')

    // 后端此刻的 mine_count = 62(它已经算上这条了)
    // ⇒ 前端缓存的也必须是 62 ⇒ 否则侧栏标题 = 61 + 0 = 61 ⇒ **比实际少 1**
    // ⭐ 这条是 8-H 自己的实现引入的: 计数从"数已加载列表"换成
    //   "后端总数 + 草稿数"之后, 草稿**转正**的那一刻两份数必须交接上。
    expect(useConversationStore.getState().mineCount).toBe(62)
  })

  it('⭐⭐ 本来就不是草稿的会话(标记本就是 undefined) ⇒ 不能 +1', async () => {
    mockedGet.mockResolvedValue(page(50, 71, { mine_count: 61, others_count: 10 }))
    await useConversationStore.getState().loadFromServer()

    // 服务端来的会话: local_draft 本来就是 undefined ⇒ 后端早就算上它了
    useConversationStore.getState().clearDraftFlag('c_0')

    expect(useConversationStore.getState().mineCount).toBe(61)
  })
})

// ============================================================
// 3. store: 删会话后计数不能陈旧
// ============================================================

describe('conversation store · 删除后计数要跟着走 (8-H)', () => {
  it('⭐⭐ 删掉自己的一条 ⇒ mine_count -1', async () => {
    mockedGet.mockResolvedValue(page(5, 5, { mine_count: 5, others_count: 0 }))
    await useConversationStore.getState().loadFromServer()

    await useConversationStore.getState().remove('c_0')

    expect(useConversationStore.getState().mineCount).toBe(4)
  })

  it('⭐⭐ 删掉别人的一条 ⇒ others_count -1(不是 mine_count)', async () => {
    mockedGet.mockResolvedValue({
      conversations: [
        { ...page(1, 2).conversations[0], id: 'other_1', owner_id: 'u_other' },
      ],
      total: 2,
      mine_count: 1,
      others_count: 1,
    })
    await useConversationStore.getState().loadFromServer()

    await useConversationStore.getState().remove('other_1')

    expect(useConversationStore.getState().othersCount).toBe(0)
    expect(useConversationStore.getState().mineCount).toBe(1)
  })

  it('⭐⭐⭐ 删掉**本地草稿**不能扣 mine_count(它从来没进过后端的数)', async () => {
    mockedGet.mockResolvedValue(page(5, 5, { mine_count: 5, others_count: 0 }))
    await useConversationStore.getState().loadFromServer()
    const draft = useConversationStore.getState().create('草稿')

    await useConversationStore.getState().remove(draft.id)

    expect(useConversationStore.getState().mineCount).toBe(5)
  })
})
