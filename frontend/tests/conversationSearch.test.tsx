/**
 * conversationSearch.test.tsx — 8-K 守卫: 会话搜索必须是**服务端**的
 *
 * ⭐⭐⭐ 这条守卫守的是 8-K 实测到的真缺陷:
 *
 *   侧栏搜索框写「搜索历史会话」⇒ 用户读作**我能搜到我所有的会话**。
 *   而旧实现是**前端**对**已加载的那一页**(≤50)做的客户端过滤
 *   ⇒ 排在第一页之外的会话**根本搜不到** ⇒ 用户以为对话丢了。
 *
 *   ⭐ 探针实测(backend/tests/zzprobe_search.py, 收工后删):
 *     · 第一页 50 行里含关键字的标题 = **0** 条(目标那条排在第 56 位);
 *     · 带 `?q=` 的请求 **HTTP 200**, 返回**同样** 50 行、**同样** total=60
 *       ⇒ 后端**完全不认识**搜索参数(FastAPI 静默忽略未知参数)。
 *
 * 这一组钉住七件事:
 *   ① 搜索词**必须发给后端**(而不是前端过滤已加载页);
 *   ② 空搜索 ⇒ **不带 q**(后端空 q ⇒ 不过滤);
 *   ③ **过期响应必须被丢弃**(慢的旧响应不能覆盖新结果);
 *   ④ 一串按键只发**一次**请求(防抖);
 *   ⑤ 翻页必须**带上搜索词**(否则翻页拉回未过滤的行);
 *   ⑥ 命中数**来自后端**(不是前端数已加载页);
 *   ⑦ ⭐⭐⭐ 搜索的服务端重载**不能抹掉本地草稿**(G-13, 数据丢失级)。
 *
 * ⭐ 判据落在**界面上真的看得见的东西**上(请求参数 / 界面文字),
 *   不是"store 里有没有那个字段" —— 字段存对了但界面没用它 ⇒ 守卫要能红。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, act } from '@testing-library/react'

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
const { getConversations } = await import('../src/api/chat')
const Sidebar = (await import('../src/components/Sidebar')).default

const mockedGet = getConversations as unknown as ReturnType<typeof vi.fn>

const MY_ID = 'u_me'

/** 真实计时器下等一会儿(防抖是 250ms ⇒ 这里留足余量)。 */
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

/** 等一次防抖 + 随之而来的服务端重载落地。 */
async function settle() {
  await act(async () => {
    await sleep(400)
  })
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
  })
  mockedGet.mockReset()
})

afterEach(() => {
  cleanup()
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

/** 侧栏外壳: conversations 必须**订阅** store, 否则服务端重载后界面不会更新。 */
function Harness() {
  const conversations = useConversationStore((s) => s.conversations)
  return (
    <Sidebar
      conversations={conversations}
      activeId={null}
      onSelect={vi.fn()}
      onDelete={vi.fn()}
      onRename={vi.fn()}
      onCreate={vi.fn()}
    />
  )
}

/** 渲染侧栏并取回搜索框 + 界面文字。 */
function renderSidebar() {
  const { container } = render(<Harness />)
  const input = container.querySelector('input') as HTMLInputElement
  expect(input, '侧栏没有搜索框 —— 用户没法搜索').toBeTruthy()
  return {
    container,
    input,
    text: () => container.textContent || '',
    groupTitles: () =>
      Array.from(container.querySelectorAll('.conv-group-title')).map(
        (el) => (el.textContent || '').trim(),
      ),
  }
}

// ============================================================
// 1. ⭐⭐⭐ 搜索词必须**发给后端**
// ============================================================

describe('conversation store · 搜索必须是服务端的 (8-K)', () => {
  it('⭐⭐⭐ 搜索词必须随请求发给后端(不是前端过滤已加载页)', async () => {
    mockedGet.mockResolvedValue(page(2, 2, { mine_count: 2, others_count: 0 }))

    useConversationStore.getState().setSearchQuery('报销')
    await settle()

    const calls = mockedGet.mock.calls
    expect(calls.length).toBeGreaterThan(0)
    // ⭐ 第三个参数就是 q —— 位置写错 ⇒ 后端静默忽略 ⇒ 前端看起来"搜索没反应"
    expect(calls.at(-1)![2]).toBe('报销')
    // 搜索词必须**存在 store 里**: 翻页(另一个入口)也要靠它才知道带不带 q
    expect(useConversationStore.getState().searchQuery).toBe('报销')
  })

  it('⭐⭐ 空搜索 ⇒ 请求不带 q(后端空 q ⇒ 完全不过滤)', async () => {
    mockedGet.mockResolvedValue(page(3, 3))

    await useConversationStore.getState().loadFromServer()
    expect(mockedGet.mock.calls.at(-1)![2]).toBe('')

    // ⭐ 搜过之后**清空**搜索 ⇒ 也必须回到"不带 q"
    useConversationStore.setState({ searchQuery: '报销' })
    await useConversationStore.getState().loadFromServer()
    expect(mockedGet.mock.calls.at(-1)![2]).toBe('报销')

    useConversationStore.setState({ searchQuery: '' })
    await useConversationStore.getState().loadFromServer()
    expect(mockedGet.mock.calls.at(-1)![2]).toBe('')
  })

  it('⭐⭐ 一串按键只发**一次**请求(防抖, 不打爆后端)', async () => {
    mockedGet.mockResolvedValue(page(1, 1, { mine_count: 1, others_count: 0 }))

    useConversationStore.getState().setSearchQuery('报')
    useConversationStore.getState().setSearchQuery('报销')
    useConversationStore.getState().setSearchQuery('报销标')
    await settle()

    expect(mockedGet).toHaveBeenCalledTimes(1)
    expect(mockedGet.mock.calls[0][2]).toBe('报销标')
  })

  it('⭐⭐ 翻页必须带上当前搜索词(否则翻页拉回未过滤的行)', async () => {
    mockedGet.mockImplementation(async () => ({
      conversations: page(50, 120).conversations,
      total: 120,
      mine_count: 120,
      others_count: 0,
    }))

    useConversationStore.setState({ searchQuery: '报销' })
    await useConversationStore.getState().loadFromServer()
    await useConversationStore.getState().loadMore()

    const last = mockedGet.mock.calls.at(-1)!
    expect(last[2], '翻页没带搜索词 ⇒ 翻下去会把未过滤的行混进来').toBe('报销')
    // ⭐ offset 仍是"服务器给了多少行"(8-I 的游标口径, 不许被草稿/补行顶掉)
    expect(last[1]).toBe(50)
  })
})

// ============================================================
// 2. ⭐⭐⭐ 过期响应必须被丢弃(慢的旧响应不能覆盖新结果)
// ============================================================

describe('conversation store · 搜索的响应竞态 (8-K)', () => {
  it('⭐⭐⭐ 慢的旧响应后到 ⇒ 必须被丢弃(不能覆盖新结果)', async () => {
    let resolveOld: ((v: unknown) => void) | null = null
    let resolveNew: ((v: unknown) => void) | null = null
    const oldPromise = new Promise((r) => {
      resolveOld = r
    })
    const newPromise = new Promise((r) => {
      resolveNew = r
    })

    mockedGet.mockImplementation(async (_l: number, _o: number, q = '') => {
      if (q === '旧词') return oldPromise
      if (q === '新词') return newPromise
      return page(1, 1, { mine_count: 1, others_count: 0 })
    })

    // 第一串: 旧词(请求慢, 一直不返回)
    useConversationStore.getState().setSearchQuery('旧词')
    await settle()
    // 第二串: 新词(请求快)
    useConversationStore.getState().setSearchQuery('新词')
    await settle()

    // 新结果先到 ⇒ 落地
    await act(async () => {
      ;(resolveNew as (v: unknown) => void)({
        conversations: [{ ...page(1, 1).conversations[0], id: 'new_1', title: '新结果' }],
        total: 1,
        mine_count: 1,
        others_count: 0,
      })
      await sleep(20)
    })
    expect(
      useConversationStore.getState().conversations.map((c) => c.title),
    ).toEqual(['新结果'])

    // ⭐⭐⭐ 旧结果后到 ⇒ **必须被丢弃**
    await act(async () => {
      ;(resolveOld as (v: unknown) => void)({
        conversations: [{ ...page(1, 1).conversations[0], id: 'old_1', title: '旧结果' }],
        total: 1,
        mine_count: 1,
        others_count: 0,
      })
      await sleep(20)
    })
    expect(
      useConversationStore.getState().conversations.map((c) => c.title),
      '旧的慢响应覆盖了新结果 —— 用户搜了新的却看到旧的命中',
    ).toEqual(['新结果'])
  })
})

// ============================================================
// 3. ⭐⭐⭐ G-13: 搜索的服务端重载不能抹掉本地草稿
// ============================================================

describe('conversation store · 搜索不能抹掉本地草稿 (8-K · G-13)', () => {
  it('⭐⭐⭐ 本地草稿必须在服务端重载后**活下来**(含它的消息)', async () => {
    mockedGet.mockResolvedValue(page(1, 1, { mine_count: 1, others_count: 0 }))
    await useConversationStore.getState().loadFromServer()

    const draft = useConversationStore.getState().create('草稿会话')
    useConversationStore.getState().addMessage({
      id: 'm_1',
      role: 'user',
      content: '我这个问题不能丢',
      created_at: '2026-01-01T00:00:00',
    })

    // 搜索 ⇒ 触发一次服务端重载(替换分支)
    useConversationStore.getState().setSearchQuery('报销')
    await settle()

    const kept = useConversationStore
      .getState()
      .conversations.find((c) => c.id === draft.id)
    expect(
      kept,
      '搜索把用户的本地草稿会话抹掉了 —— 正在流式输出的提问与回答会一起消失',
    ).toBeTruthy()
    expect(
      kept!.messages.some((m) => m.content.includes('我这个问题不能丢')),
      '草稿会话还在, 但它内存里的消息没了 ⇒ 用户的问题被吞了',
    ).toBe(true)
  })

  it('⭐⭐ 草稿与服务端行**同 id** 时不能出现两行同名会话', async () => {
    const draft = useConversationStore.getState().create('草稿')
    // 后端已经有这一行(草稿落库了, 但 clearDraftFlag 还没跑到)
    mockedGet.mockResolvedValue({
      conversations: [
        { ...page(1, 1).conversations[0], id: draft.id, title: '草稿' },
      ],
      total: 1,
      mine_count: 1,
      others_count: 0,
    })

    await useConversationStore.getState().loadFromServer()

    const rows = useConversationStore
      .getState()
      .conversations.filter((c) => c.id === draft.id)
    expect(rows.length, '同一条会话在侧栏出现了两行').toBe(1)
  })
})

// ============================================================
// 4. 界面: 搜不到 / 命中数 / 二次过滤
// ============================================================

describe('Sidebar · 搜索的界面表现 (8-K)', () => {
  it('⭐⭐⭐ 搜不到时显示「无匹配结果」而不是「暂无历史会话」', async () => {
    mockedGet.mockImplementation(async (_l: number, _o: number, q = '') =>
      q.trim()
        ? { conversations: [], total: 0 }
        : page(3, 3, { mine_count: 3, others_count: 0 }),
    )
    await useConversationStore.getState().loadFromServer()

    const ui = renderSidebar()
    fireEvent.change(ui.input, { target: { value: '查无此会话' } })
    await settle()

    expect(ui.text()).toContain('无匹配结果')
    expect(
      ui.text(),
      '搜不到时写「暂无历史会话」⇒ 用户读作"我的会话全没了"',
    ).not.toContain('暂无历史会话')
  })

  it('⭐⭐ 搜索时的命中数来自后端(不是前端数已加载页)', async () => {
    mockedGet.mockImplementation(async (_l: number, _o: number, q = '') =>
      q.trim()
        ? {
            conversations: [
              { ...page(1, 1).conversations[0], id: 'hit_1', title: '报销流程咨询' },
            ],
            // ⭐ 后端说命中 7 条(全量命中, 不止这一页)
            total: 7,
            mine_count: 7,
            others_count: 0,
          }
        : page(50, 60, { mine_count: 60, others_count: 0 }),
    )
    await useConversationStore.getState().loadFromServer()

    const ui = renderSidebar()
    fireEvent.change(ui.input, { target: { value: '报销' } })
    await settle()

    const titles = ui.groupTitles().join(' | ')
    expect(titles).toContain('我的会话 (7)')
    expect(titles, '前端自己数命中行 ⇒ 范围被缩回"已加载的那一页"').not.toContain(
      '我的会话 (1)',
    )
  })

  it('⭐⭐⭐ 服务端返回的行**不得**被前端再过滤一次', async () => {
    mockedGet.mockImplementation(async (_l: number, _o: number, q = '') =>
      q.trim()
        ? {
            // 服务端已经过滤过了 —— 这一行的标题**故意不含**关键词
            conversations: [
              { ...page(1, 1).conversations[0], id: 'srv_1', title: '与关键词无关的行' },
            ],
            total: 1,
            mine_count: 1,
            others_count: 0,
          }
        : page(3, 3, { mine_count: 3, others_count: 0 }),
    )
    await useConversationStore.getState().loadFromServer()

    const ui = renderSidebar()
    fireEvent.change(ui.input, { target: { value: '报销' } })
    await settle()

    expect(
      ui.text(),
      '前端对服务端行又过滤了一遍 ⇒ 语义退回"按已加载的那一页过滤"',
    ).toContain('与关键词无关的行')
  })

  it('⭐⭐ 本地草稿(还没落库)仍走客户端过滤', async () => {
    mockedGet.mockResolvedValue(page(1, 1, { mine_count: 1, others_count: 0 }))
    await useConversationStore.getState().loadFromServer()
    useConversationStore.getState().create('不匹配的草稿')
    useConversationStore.getState().create('报销匹配的草稿')

    const ui = renderSidebar()
    fireEvent.change(ui.input, { target: { value: '报销' } })
    // ⚠️ **不等**防抖 ⇒ 服务端重载还没发生 ⇒ 草稿仍在列表里
    //   (草稿还没落库 ⇒ 服务端不知道它 ⇒ 只能靠客户端过滤)

    expect(ui.text()).toContain('报销匹配的草稿')
    expect(ui.text(), '不匹配的草稿没有被过滤掉').not.toContain('不匹配的草稿')
  })
})
