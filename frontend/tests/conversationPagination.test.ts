/**
 * conversationPagination.test.ts — 会话分页 + 归属分区
 *
 * ⭐ 这组测试守的是 2026-09-29 的两个问题:
 *   1. 列表无分页 — 会话涨到几百条时一次性拉全量、前端全量渲染
 *   2. 455 条孤儿会话混在列表里, 用户误以为"看到了别人的对话"
 *
 * 以及随之而来的新需求: 侧栏要"明显区分自己的与他人的对话"。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'

vi.mock('../src/api/chat', () => ({
  getConversations: vi.fn(),
  getConversation: vi.fn(async () => ({ messages: [] })),
  deleteConversation: vi.fn(async () => ({ deleted: true })),
  renameConversation: vi.fn(async () => ({ ok: true })),
  pinConversation: vi.fn(async () => ({ ok: true, id: 'x', pinned: false })),
}))

const { useConversationStore } = await import('../src/stores/conversation')
const { getConversations } = await import('../src/api/chat')
const mocked = getConversations as unknown as ReturnType<typeof vi.fn>

beforeEach(() => {
  useConversationStore.setState({
    conversations: [],
    activeConversationId: null,
    total: 0,
    hasMore: false,
    loadingMore: false,
  })
  mocked.mockReset()
})

/** 造一页服务端数据 */
function page(n: number, prefix: string, total: number) {
  return {
    conversations: Array.from({ length: n }, (_, i) => ({
      id: `${prefix}_${i}`,
      title: `${prefix}会话${i}`,
      created_at: '2026-01-01T00:00:00',
      updated_at: '2026-01-01T00:00:00',
      message_count: 2,
      owner_id: 'me',
      owner_name: 'me',
    })),
    total,
  }
}

describe('conversation store · 分页加载', () => {
  it('⭐ 首屏传 limit/offset 并替换列表', async () => {
    mocked.mockResolvedValue(page(50, 'a', 120))
    await useConversationStore.getState().loadFromServer()

    // ⚠️ 8-K: 列表接口多了**第三个参数** `q`(搜索词, 空 = 不搜索)
    //   ⇒ 这里必须**逐字**带上 `''` —— `toHaveBeenCalledWith` 是**精确**匹配:
    //   少写一个参数就不是"同一个调用"了。
    expect(mocked).toHaveBeenCalledWith(50, 0, '')
    const s = useConversationStore.getState()
    expect(s.conversations).toHaveLength(50)
    expect(s.total).toBe(120)
    expect(s.hasMore).toBe(true)
  })

  it('⭐ loadMore 用已加载条数当 offset, 并**追加**', async () => {
    mocked.mockResolvedValueOnce(page(50, 'a', 120))
    await useConversationStore.getState().loadFromServer()
    expect(useConversationStore.getState().conversations).toHaveLength(50)

    mocked.mockResolvedValueOnce(page(50, 'b', 120))
    await useConversationStore.getState().loadMore()

    // ⚠️ 8-K: 第三个参数是**搜索词**(空 = 不搜索) ⇒ 必须逐字带上 `''`。
    expect(mocked).toHaveBeenLastCalledWith(50, 50, '')
    const s = useConversationStore.getState()
    expect(s.conversations).toHaveLength(100)
    expect(s.hasMore).toBe(true)
  })

  it('⭐ 追加是**新引用** (否则 selector 不触发, 侧栏不刷新)', async () => {
    mocked.mockResolvedValueOnce(page(50, 'a', 120))
    await useConversationStore.getState().loadFromServer()
    const before = useConversationStore.getState().conversations

    mocked.mockResolvedValueOnce(page(10, 'b', 60))
    await useConversationStore.getState().loadFromServer(true)
    const after = useConversationStore.getState().conversations

    expect(after).not.toBe(before)
  })

  it('最后一页 hasMore=false', async () => {
    mocked.mockResolvedValue({ conversations: page(30, 'a', 30).conversations, total: 30 })
    await useConversationStore.getState().loadFromServer()
    expect(useConversationStore.getState().hasMore).toBe(false)
  })

  it('⭐ 去重: 翻页期间后端返回重复 id 不产生重复条目', async () => {
    mocked.mockResolvedValueOnce(page(50, 'a', 100))
    await useConversationStore.getState().loadFromServer()

    // 第二页与第一页重叠 3 条 (新会话插入导致的 offset 漂移)
    const dup = [...page(47, 'a', 100).conversations.slice(0, 3), ...page(47, 'b', 100).conversations.slice(3)]
    mocked.mockResolvedValueOnce({ conversations: dup, total: 100 })
    await useConversationStore.getState().loadMore()

    const ids = useConversationStore.getState().conversations.map((c) => c.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('⭐ loadMore 并发保护: 连续调用只发一次请求', async () => {
    mocked.mockResolvedValue(page(50, 'a', 120))
    await useConversationStore.getState().loadFromServer()
    mocked.mockClear()

    let resolveFn: (v: any) => void = () => {}
    mocked.mockImplementation(() => new Promise((res) => { resolveFn = res }))

    const p1 = useConversationStore.getState().loadMore()
    const p2 = useConversationStore.getState().loadMore()  // 滚动事件高频
    const p3 = useConversationStore.getState().loadMore()
    resolveFn(page(50, 'b', 120))
    await Promise.all([p1, p2, p3])

    expect(mocked).toHaveBeenCalledTimes(1)
  })

  it('hasMore=false 时 loadMore 不发请求', async () => {
    mocked.mockResolvedValue({ conversations: page(10, 'a', 10).conversations, total: 10 })
    await useConversationStore.getState().loadFromServer()
    mocked.mockClear()

    await useConversationStore.getState().loadMore()
    expect(mocked).not.toHaveBeenCalled()
  })

  it('空列表也同步 total/hasMore (否则侧栏永远转圈)', async () => {
    mocked.mockResolvedValue({ conversations: [], total: 0 })
    await useConversationStore.getState().loadFromServer()
    const s = useConversationStore.getState()
    expect(s.conversations).toEqual([])
    expect(s.total).toBe(0)
    expect(s.hasMore).toBe(false)
  })
})

describe('conversation store · total 随增删同步', () => {
  it('新建会话 → total +1', () => {
    mocked.mockResolvedValue({ conversations: page(10, 'a', 10).conversations, total: 10 })
    return useConversationStore.getState().loadFromServer().then(() => {
      const before = useConversationStore.getState().total
      useConversationStore.getState().create('新会话')
      expect(useConversationStore.getState().total).toBe(before + 1)
    })
  })

  it('删除会话 → total -1', async () => {
    mocked.mockResolvedValue({ conversations: page(10, 'a', 10).conversations, total: 10 })
    await useConversationStore.getState().loadFromServer()

    const id = useConversationStore.getState().conversations[0].id
    await useConversationStore.getState().remove(id)

    expect(useConversationStore.getState().total).toBe(9)
    expect(useConversationStore.getState().hasMore).toBe(false)
  })

  it('⭐ 删除不存在的 id 时 total 不变 (不会减成负数)', async () => {
    mocked.mockResolvedValue({ conversations: page(10, 'a', 10).conversations, total: 10 })
    await useConversationStore.getState().loadFromServer()

    await useConversationStore.getState().remove('not_exists')
    expect(useConversationStore.getState().total).toBe(10)
  })
})

// ============================================================
// 归属分区判定
// ============================================================

describe('会话归属判定 · 我的 vs 其他用户', () => {
  /** 复刻 Sidebar 的 isOwn 规则 —— 缺省即自己 */
  const isOwn = (c: { owner_id?: string }, myId: string) =>
    !c.owner_id || c.owner_id === myId

  it('⭐ 本地新建会话 (无 owner_id) 归"我的" — 不能掉进他人区', () => {
    expect(isOwn({ owner_id: undefined }, 'u1')).toBe(true)
    expect(isOwn({}, 'u1')).toBe(true)
  })

  it('owner_id === myId 归"我的"', () => {
    expect(isOwn({ owner_id: 'u1' }, 'u1')).toBe(true)
  })

  it('owner_id !== myId 归"他人"', () => {
    expect(isOwn({ owner_id: 'u2' }, 'u1')).toBe(false)
  })

  it('⭐ 孤儿会话 (owner_name 为占位符) 归"他人" 且归属名可读', () => {
    const orphan = { owner_id: 'ghost', owner_name: '(已删除用户)' }
    expect(isOwn(orphan, 'u1')).toBe(false)
    expect(orphan.owner_name).toBe('(已删除用户)')
  })

  it('按 isOwn 分区后各区保持原顺序 (不打乱 updated_at DESC)', () => {
    const list = [
      { id: '1', owner_id: 'u2', ts: 5 },
      { id: '2', owner_id: 'u1', ts: 4 },
      { id: '3', owner_id: 'u2', ts: 3 },
      { id: '4', owner_id: 'u1', ts: 2 },
    ]
    const mine = list.filter((c) => isOwn(c, 'u1'))
    const others = list.filter((c) => !isOwn(c, 'u1'))
    expect(mine.map((c) => c.id)).toEqual(['2', '4'])
    expect(others.map((c) => c.id)).toEqual(['1', '3'])
  })

  it('普通用户 (全是自己的) → 他人区为空, 不应渲染分区标题', () => {
    const list = [{ id: '1', owner_id: 'u1' }, { id: '2', owner_id: 'u1' }]
    const mine = list.filter((c) => isOwn(c, 'u1'))
    const others = list.filter((c) => !isOwn(c, 'u1'))
    expect(others).toHaveLength(0)
  })
})
