/**
 * conversationLifecycle.test.ts — 会话生命周期 (批次 8-V)
 *
 * ⭐ 这组测试守的是「会话」这个东西的生命周期, 而不是某一个组件:
 *
 *   D1  切走会话 ⇒ 这一轮的字必须落回**原来那条**会话 (不能写进新选中的那条)
 *   D2  删掉的会话不许复活 (前端不许补回列表; 后端不许落库 —— 见 backend/tests)
 *   D4  删掉一条**挂起追问**的会话 ⇒ 横幅的数与目标必须同步
 *   D5  删掉一条 ⇒ 翻页游标要收缩 (否则服务端第 N 行永远看不到)
 *   D8  重命名/发消息后本地列表要重排 (否则刷新一下就跳位)
 *
 * ⚠️ 断言全部打在**效果**上 (状态长什么样), 不打实现细节:
 *   · D1 断的是"字落在哪条会话" ⇒ 读 conversations 里的消息内容
 *   · D4 断的是"横幅的数与目标" ⇒ 读 pendingCount / pendingConversations
 *   · D5 断的是"下一次翻页请求的 offset" ⇒ 读 getConversations 的调用参数
 *   · D8 断的是"列表顺序" ⇒ 读 conversations 的 id 顺序
 *
 * ⚠️ 唯二读源码的是**接线**断言 (rail 的 onSelect 有没有调 abortOnSwitch)
 *   —— 组件级接线在 vitest 里代价太高; 它的效果级覆盖在
 *      e2e/conversationLifecycle.spec.ts (真实点击)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

// ============================================================
// SSE 帧队列 (喂给 mock 掉的 XStream)
// ============================================================
const sseQueue = vi.hoisted(() => ({
  frames: [] as string[],
  waiters: [] as Array<() => void>,
  error: null as any,
}))

// ⚠️ chat store 顶层 import 了 @ant-design/x(XStream), 其内部 antd 的
//   directory import 绕过 vitest 的 alias (见 chatStoreStreaming.test.ts)。
//   这里用一个**可控的帧队列**替身: 帧什么时候来、什么时候抛 AbortError
//   都由用例决定 ⇒ 不依赖真实网络, 也不依赖 LLM。
vi.mock('@ant-design/x', () => {
  const XStream = () =>
    (async function* () {
      for (;;) {
        if (sseQueue.error) {
          const e = sseQueue.error
          sseQueue.error = null
          throw e
        }
        const frame = sseQueue.frames.shift()
        if (frame !== undefined) {
          yield { data: frame }
          continue
        }
        await new Promise<void>((resolveWait) => {
          sseQueue.waiters.push(resolveWait)
        })
      }
    })()
  // ⚠️ 必须**同时**给 default: chat store 里是 `await import('@ant-design/x')`
  //   (动态 import) ⇒ vitest 的 interop 会去取 default, 缺了就抛
  //   'No "default" export is defined on the mock' ⇒ 那条错会走进 sendMessage
  //   的 catch 分支, 把正文写成 '[错误] ...' ⇒ 断言看到的是**假象**。
  return { XStream, default: { XStream } }
})

// ⚠️ auth store 也从 ../api/client 导入 —— mock 必须**给全**它用到的导出,
//   否则 import 阶段就报 "does not provide an export named ..."。
vi.mock('../src/api/client', () => ({
  fetchStream: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
  getAccessToken: vi.fn(() => null),
  getRefreshToken: vi.fn(() => null),
  setTokens: vi.fn(),
  clearTokens: vi.fn(),
  ApiError: class ApiError extends Error {},
  isForbiddenError: vi.fn(() => false),
  request: vi.fn(async () => ({})),
  requestRaw: vi.fn(async () => ({ ok: true })),
  login: vi.fn(async () => ({})),
  changePassword: vi.fn(async () => ({})),
  currentUser: vi.fn(async () => ({ id: 'u_me', username: 'me', roles: [] })),
  logout: vi.fn(async () => ({})),
}))

vi.mock('../src/api/chat', () => ({
  getConversations: vi.fn(),
  getConversation: vi.fn(async () => ({ messages: [] })),
  deleteConversation: vi.fn(async () => ({ deleted: true })),
  renameConversation: vi.fn(async () => ({ ok: true })),
  pinConversation: vi.fn(async () => ({ ok: true, id: 'x', pinned: false })),
  createConversation: vi.fn(async () => ({ ok: true })),
  submitFeedback: vi.fn(async () => ({ ok: true })),
}))

const { useConversationStore, promoteConversation } = await import('../src/stores/conversation')
const { useChatStore } = await import('../src/stores/chat')
const { fetchStream } = await import('../src/api/client')
const { getConversations, getConversation } = await import('../src/api/chat')

const mockedFetchStream = fetchStream as unknown as ReturnType<typeof vi.fn>
const mockedGetConversations = getConversations as unknown as ReturnType<typeof vi.fn>
const mockedGetConversation = getConversation as unknown as ReturnType<typeof vi.fn>

const railSrc = readFileSync(resolve(__dirname, '../src/components/ConversationListPanel.tsx'), 'utf-8')

const T = '2026-01-01T00:00:00'

beforeEach(() => {
  sseQueue.frames = []
  sseQueue.waiters = []
  sseQueue.error = null

  mockedFetchStream.mockReset()
  mockedFetchStream.mockImplementation(
    async (_url: string, _body: unknown, signal?: AbortSignal) => {
      if (signal) {
        signal.addEventListener('abort', () => {
          sseQueue.error = new DOMException('Aborted', 'AbortError')
          sseQueue.waiters.splice(0).forEach((w) => w())
        })
      }
      return { ok: true, body: null } as unknown as Response
    },
  )
  mockedGetConversations.mockReset()
  mockedGetConversation.mockReset()
  mockedGetConversation.mockResolvedValue({ messages: [] })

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
    deletedIds: [],
  })
  useChatStore.setState({
    isStreaming: false,
    stopNotice: false,
    error: null,
    thinkingSteps: [],
    thinkingNow: null,
    sources: [],
    transfer: null,
    actions: [],
  })
})

/** 造一条会话 */
function conv(id: string, extra: Record<string, any> = {}) {
  return {
    id,
    title: `会话${id}`,
    created_at: T,
    updated_at: T,
    messages: [] as any[],
    ...extra,
  }
}

/** 造一条消息 */
function msg(id: string, role: 'user' | 'assistant', content: string) {
  return { id, role, content, created_at: T }
}

/** 取某条会话的最后一条消息内容 */
function lastText(id: string): string {
  const c = useConversationStore.getState().conversations.find((x) => x.id === id)
  if (!c || c.messages.length === 0) return ''
  return c.messages[c.messages.length - 1].content
}

// ============================================================
// D1 · 切走会话 ⇒ 字必须落回原来那条
// ============================================================

describe('会话生命周期 · D1 写回按会话归属', () => {
  it('⭐⭐ 切走会话后, 这一轮的字仍落在原会话 (不写进新选中的那条)', async () => {
    useConversationStore.setState({
      conversations: [
        conv('A'),
        conv('B', { messages: [msg('b1', 'assistant', 'B 的已有回答')] }),
      ],
      activeConversationId: 'A',
    })

    // A 上发起一轮 (流不结束)
    const sendPromise = useChatStore.getState().sendMessage('问题')

    // 用户切到 B
    useConversationStore.getState().setActive('B')

    // 这一轮又来了一段字
    useChatStore.getState().handleSSEEvent({ type: 'token', content: '属于A的答案' })

    // 切走 ⇒ 中止这一轮 (缓冲里未放出的字被冲回**这一轮所属的会话**)
    useChatStore.getState().abortOnSwitch()

    await sendPromise

    // ⭐ 字在 A 里
    expect(lastText('A')).toContain('属于A的答案')
    // ⭐ B 一个字都没多 (B 的已有回答原样不动)
    expect(lastText('B')).toBe('B 的已有回答')
  })

  it('⭐⭐ 中止标记也写在原会话 (不在别的会话里说谎)', async () => {
    useConversationStore.setState({
      conversations: [conv('A'), conv('B', { messages: [msg('b1', 'assistant', 'B 的已有回答')] })],
      activeConversationId: 'A',
    })

    const sendPromise = useChatStore.getState().sendMessage('问题')
    useConversationStore.getState().setActive('B')
    useChatStore.getState().abortOnSwitch()
    await sendPromise

    expect(lastText('A')).toContain('已停止生成')
    expect(lastText('B')).toBe('B 的已有回答')
  })

  it('⭐ 切走中止**不置** stopNotice (横幅是全局瞬时态, 在别的会话上弹是说谎)', async () => {
    useConversationStore.setState({
      conversations: [conv('A'), conv('B', { messages: [msg('b1', 'assistant', 'B 的已有回答')] })],
      activeConversationId: 'A',
    })

    const sendPromise = useChatStore.getState().sendMessage('问题')
    useConversationStore.getState().setActive('B')
    useChatStore.getState().abortOnSwitch()
    await sendPromise

    expect(useChatStore.getState().stopNotice).toBe(false)
  })

  it('⭐ 切走中止后 isStreaming 归 false (别的会话不许显示"正在生成")', async () => {
    useConversationStore.setState({ conversations: [conv('A')], activeConversationId: 'A' })

    const sendPromise = useChatStore.getState().sendMessage('问题')
    expect(useChatStore.getState().isStreaming).toBe(true)

    useChatStore.getState().abortOnSwitch()
    await sendPromise

    expect(useChatStore.getState().isStreaming).toBe(false)
  })

  it('⭐ 用户主动停止**仍会**置 stopNotice (与"切走"区分开)', () => {
    useConversationStore.setState({ conversations: [conv('A')], activeConversationId: 'A' })
    useChatStore.getState().stopGeneration()
    expect(useChatStore.getState().stopNotice).toBe(true)
  })

  it('⭐⭐⭐ 缓冲被中止后再来的迟到 token, 仍落在这一轮所属的会话', async () => {
    // ⭐⭐⭐ 这条守的是**无缓冲**那条路径 (handleSSEEvent 的 else 分支):
    //   有缓冲时 token 进队列, 由缓冲的闭包捕获落点 ⇒ 落点天然正确;
    //   **没有缓冲时**(用户按了停止 / 缓冲已被清空)才走直写分支 ——
    //   而那一支若按"当前选中会话"落点, 迟到的帧就会写进别的会话。
    //   ⚠️ 真实场景: 用户点「停止」后, 网络上已经到达但没处理的帧仍会进来
    //   ⇒ 界面出现"我明明停了, 字还在冒出来", 且冒到了**别的会话**里。
    useConversationStore.setState({
      conversations: [
        conv('A'),
        conv('B', { messages: [msg('b1', 'assistant', 'B 的已有回答')] }),
      ],
      activeConversationId: 'A',
    })

    const sendPromise = useChatStore.getState().sendMessage('问题')
    useConversationStore.getState().setActive('B')

    // 用户按「停止」⇒ 缓冲被清空 (activeBuffer = null), 但这一轮归属仍是 A
    useChatStore.getState().stopGeneration()

    // 一帧迟到的 token 到达 ⇒ 走无缓冲的直写分支
    useChatStore.getState().handleSSEEvent({ type: 'token', content: '迟到的字' })

    expect(lastText('A')).toContain('迟到的字')
    expect(lastText('B')).toBe('B 的已有回答')

    await sendPromise
  })

  it('⭐⭐ 写气泡的原语只写**指定**的那条会话 (不碰当前选中的)', () => {
    useConversationStore.setState({
      conversations: [
        conv('A', { messages: [msg('a1', 'assistant', 'A 的回答')] }),
        conv('B', { messages: [msg('b1', 'assistant', 'B 的回答')] }),
      ],
      activeConversationId: 'B',
    })

    useConversationStore.getState().appendToMessageOf('A', '追加')

    expect(lastText('A')).toBe('A 的回答追加')
    expect(lastText('B')).toBe('B 的回答')
  })

  it('⭐⭐ replace 也只写指定的那条会话 (safety 改写的是这一轮的回答)', () => {
    useConversationStore.setState({
      conversations: [
        conv('A', { messages: [msg('a1', 'assistant', 'A 的原答案')] }),
        conv('B', { messages: [msg('b1', 'assistant', 'B 的回答')] }),
      ],
      activeConversationId: 'B',
    })

    useConversationStore.getState().replaceMessageOf('A', 'A 的改写答案')

    expect(lastText('A')).toBe('A 的改写答案')
    expect(lastText('B')).toBe('B 的回答')
  })

  it('⭐⭐ rail 的 onSelect / onCreate / onDelete 都必须先中止流', () => {
    // 接线断言 (效果级覆盖在 e2e/conversationLifecycle.spec.ts):
    // 组件级接线在 vitest 里代价太高, 这里钉住"三个入口都接上了"。
    const selectBlock = railSrc.slice(
      railSrc.indexOf('onSelect={(id) =>'),
      railSrc.indexOf('onCreate={() =>'),
    )
    expect(selectBlock).toContain('abortOnSwitch()')
    expect(selectBlock.indexOf('abortOnSwitch()')).toBeLessThan(selectBlock.indexOf('setActive(id)'))

    const createBlock = railSrc.slice(
      railSrc.indexOf('onCreate={() =>'),
      railSrc.indexOf('onDelete={(id) =>'),
    )
    expect(createBlock).toContain('abortOnSwitch()')

    const deleteBlock = railSrc.slice(railSrc.indexOf('onDelete={(id) =>'))
    expect(deleteBlock).toContain('abortOnSwitch()')
  })
})

// ============================================================
// D4 · 删掉挂起会话 ⇒ 横幅同步 + 不许复活
// ============================================================

describe('会话生命周期 · D4 删挂起会话', () => {
  it('⭐⭐ 删掉一条挂起会话 ⇒ pendingCount 减一 (横幅的数不许是陈旧的)', async () => {
    useConversationStore.setState({
      conversations: [conv('p1', { pending_interrupt: true }), conv('p2', { pending_interrupt: true })],
      activeConversationId: 'p2',
      pendingCount: 2,
      pendingConversations: [
        { id: 'p1', title: '挂起一', created_at: T, updated_at: T },
        { id: 'p2', title: '挂起二', created_at: T, updated_at: T },
      ],
    })

    await useConversationStore.getState().remove('p1')

    expect(useConversationStore.getState().pendingCount).toBe(1)
  })

  it('⭐⭐ 删掉一条挂起会话 ⇒ 横幅的目标列表里不再有它', async () => {
    useConversationStore.setState({
      conversations: [conv('p1', { pending_interrupt: true }), conv('p2', { pending_interrupt: true })],
      activeConversationId: 'p2',
      pendingCount: 2,
      pendingConversations: [
        { id: 'p1', title: '挂起一', created_at: T, updated_at: T },
        { id: 'p2', title: '挂起二', created_at: T, updated_at: T },
      ],
    })

    await useConversationStore.getState().remove('p1')

    const summaries = useConversationStore.getState().pendingConversations ?? []
    expect(summaries.map((p) => p.id)).toEqual(['p2'])
  })

  it('⭐⭐⭐ 删掉之后即使摘要又陈旧了, 也不许把已删会话补回列表', async () => {
    // 首屏: p1 在已加载列表里, 且挂着追问
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('p1', { pending_interrupt: true })],
      total: 1,
      pending_count: 1,
      pending_conversations: [{ id: 'p1', title: '挂起一', created_at: T, updated_at: T }],
    })
    await useConversationStore.getState().loadFromServer()

    // 用户把 p1 删了
    await useConversationStore.getState().remove('p1')
    expect(useConversationStore.getState().conversations.find((c) => c.id === 'p1')).toBeUndefined()

    // 翻页时后端仍把 p1 放在 pending_conversations 里 (删除失败/延迟 ⇒ 摘要陈旧)
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('other')],
      total: 2,
      pending_count: 1,
      pending_conversations: [{ id: 'p1', title: '挂起一', created_at: T, updated_at: T }],
    })
    await useConversationStore.getState().loadFromServer(true)

    // 点「去补充」⇒ p1 不许被补回列表
    useConversationStore.getState().setActive('p1')

    expect(useConversationStore.getState().conversations.find((c) => c.id === 'p1')).toBeUndefined()
  })

  it('⭐ 整页刷新后以后端真值为准 (deletedIds 清空)', async () => {
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('p1', { pending_interrupt: true })],
      total: 1,
      pending_count: 1,
      pending_conversations: [{ id: 'p1', title: '挂起一', created_at: T, updated_at: T }],
    })
    await useConversationStore.getState().loadFromServer()
    await useConversationStore.getState().remove('p1')

    // 整页刷新 ⇒ 后端真值回来了 ⇒ 护栏清空
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('p1', { pending_interrupt: true })],
      total: 1,
      pending_count: 1,
      pending_conversations: [{ id: 'p1', title: '挂起一', created_at: T, updated_at: T }],
    })
    await useConversationStore.getState().loadFromServer()

    expect(useConversationStore.getState().deletedIds).toEqual([])
    // 后端还在的那条, 刷新后理应重新出现 (真值优先)
    expect(useConversationStore.getState().conversations.find((c) => c.id === 'p1')).toBeDefined()
  })
})

// ============================================================
// D5 · 删除后翻页游标收缩
// ============================================================

describe('会话生命周期 · D5 删除后翻页游标', () => {
  it('⭐⭐⭐ 删掉一条服务端行 ⇒ 游标减一 (否则服务端第 N 行永远看不到)', async () => {
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('a0'), conv('a1'), conv('a2')],
      total: 120,
    })
    await useConversationStore.getState().loadFromServer()
    expect(useConversationStore.getState().serverRowsServed).toBe(3)

    await useConversationStore.getState().remove('a1')
    expect(useConversationStore.getState().serverRowsServed).toBe(2)
  })

  it('⭐⭐⭐ 效果: 删除后下一次翻页请求的 offset 跟着减 (不是继续用旧游标)', async () => {
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('a0'), conv('a1'), conv('a2')],
      total: 120,
    })
    await useConversationStore.getState().loadFromServer()

    await useConversationStore.getState().remove('a1')

    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('b0'), conv('b1')],
      total: 120,
    })
    await useConversationStore.getState().loadMore()

    // ⭐ offset = 2 (删掉一条 ⇒ 服务端窗口前移 ⇒ 从第 3 行接着拿)
    expect(mockedGetConversations).toHaveBeenLastCalledWith(50, 2, '')
  })

  it('⭐ 删本地草稿**不减**游标 (草稿从没进过服务端的窗口)', async () => {
    mockedGetConversations.mockResolvedValueOnce({
      conversations: [conv('a0'), conv('a1')],
      total: 120,
    })
    await useConversationStore.getState().loadFromServer()
    expect(useConversationStore.getState().serverRowsServed).toBe(2)

    useConversationStore.setState({
      conversations: [
        ...useConversationStore.getState().conversations,
        conv('draft', { local_draft: true }),
      ],
    })
    await useConversationStore.getState().remove('draft')

    expect(useConversationStore.getState().serverRowsServed).toBe(2)
  })
})

// ============================================================
// D8 · 本地列表重排
// ============================================================

describe('会话生命周期 · D8 本地重排', () => {
  it('⭐⭐ 重命名后这条会话提到最前 (否则刷新一下就跳位)', async () => {
    useConversationStore.setState({
      conversations: [conv('a'), conv('b'), conv('c')],
      activeConversationId: 'a',
    })

    await useConversationStore.getState().rename('c', '新名字')

    expect(useConversationStore.getState().conversations.map((c) => c.id)).toEqual(['c', 'a', 'b'])
  })

  it('⭐⭐ 发消息后这条会话提到最前 (服务端 updated_at 也顶到了最新)', () => {
    useConversationStore.setState({
      conversations: [conv('a'), conv('b')],
      activeConversationId: 'b',
    })

    useConversationStore.getState().addMessage(msg('m1', 'user', '你好'))

    expect(useConversationStore.getState().conversations.map((c) => c.id)).toEqual(['b', 'a'])
  })

  it('⭐⭐⭐ 重排后**草稿仍在最前** (草稿置顶是 8-K 的既有约定)', () => {
    useConversationStore.setState({
      conversations: [conv('draft', { local_draft: true }), conv('a'), conv('b')],
      activeConversationId: 'a',
    })

    useConversationStore.getState().addMessage(msg('m1', 'user', '你好'))

    const ids = useConversationStore.getState().conversations.map((c) => c.id)
    expect(ids[0]).toBe('draft')
    expect(ids[1]).toBe('a')
  })

  it('⭐⭐ promoteConversation 把目标排在所有草稿之后的第一位 (纯函数口径)', () => {
    const list = [
      conv('d1', { local_draft: true }),
      conv('d2', { local_draft: true }),
      conv('x'),
      conv('y'),
    ]
    const out = promoteConversation(list, 'y')
    expect(out.map((c) => c.id)).toEqual(['d1', 'd2', 'y', 'x'])
  })

  it('⭐ promoteConversation 目标不存在时原样返回 (不吞别的会话)', () => {
    const list = [conv('x'), conv('y')]
    const out = promoteConversation(list, 'nope')
    expect(out.map((c) => c.id)).toEqual(['x', 'y'])
  })
})

// ============================================================
// D9 · 载入历史与"期间新发消息"的竞态
// ============================================================

describe('会话生命周期 · D9 载入历史不许吃掉新消息', () => {
  /**
   * 造出这个竞态: 载入历史在途 (getConversation 的 promise 不 resolve),
   * 期间用户在这个会话里发了消息, 然后服务端历史才回来。
   * ⭐ 返回 release 句柄, 由用例决定何时放行 ⇒ 完全确定, 不靠计时器。
   *
   * ⚠️⚠️ 踩过的坑: 早先写成"先 `let release = noop` 再在 promise executor 里
   *   `release = resolve`, 最后 `return release`" ⇒ 返回的是**那一刻的值**
   *   (还是那个空函数), 后面重新赋值改不到已交出去的引用 ⇒ release 永远
   *   调不到真 resolve ⇒ 用例挂到超时。
   *   ⇒ 必须把 resolve 包成**对象里的方法**再交出去 (句柄而非值)。
   */
  function startFetchInFlight() {
    let resolveFn!: (v: any) => void
    const promise = new Promise((resolve) => {
      resolveFn = resolve
    })
    mockedGetConversation.mockImplementationOnce(() => promise)
    return { release: (v: any) => resolveFn(v) }
  }

  it('⭐⭐⭐ 载入历史期间用户发了消息 ⇒ 那条消息必须活下来 (不许被旧快照整个抹掉)', async () => {
    // ⭐⭐⭐ 这条守的是 8-V 浏览器级回归实测抓到的真缺陷:
    //   fetchMessages 在 await getConversation() 之后, 用**请求前抓的旧快照**
    //   (state.conversations) 写回 ⇒ 这期间用户发出的消息被**整个抹掉**
    //   ⇒ 症状: 提问在界面上凭空消失, 画布回到空态 (chat-empty-welcome 在渲染),
    //     而 isStreaming 还是 true —— 用户看到的是"我问的话不见了"。
    const { release } = startFetchInFlight()

    useConversationStore.setState({
      conversations: [conv('A')],
      activeConversationId: 'A',
    })

    // 载入历史开始 (请求在途, 还没回来)
    const pending = useConversationStore.getState().fetchMessages('A')

    // ⭐ 期间用户在这个会话里发了消息 (点 rail 切换与"发消息"并发)
    useConversationStore.getState().addMessage(msg('m1', 'user', '我刚问的问题'))

    // 服务端历史回来了 (这一刻后端还没落这条新消息)
    release({ messages: [msg('s1', 'assistant', '服务端旧回答')] })
    await pending

    const c = useConversationStore.getState().conversations.find((x) => x.id === 'A')
    expect(c?.messages.map((m) => m.content)).toContain('我刚问的问题')
  })

  it('⭐⭐⭐ 载入历史期间用户发了消息 ⇒ 旧问答也不能被吃掉 (是合并, 不是覆盖)', async () => {
    // ⭐⭐⭐ "不丢新消息"还不够: 如果修法是"期间有消息就整份放弃写回",
    //   那用户会看到**这条会话之前的问答也没了** ⇒ 切回来是空的。
    //   ⇒ 正确语义是**合并**: 服务端历史 ++ 本地独有的那几条。
    const { release } = startFetchInFlight()

    useConversationStore.setState({
      conversations: [conv('A')],
      activeConversationId: 'A',
    })

    const pending = useConversationStore.getState().fetchMessages('A')
    useConversationStore.getState().addMessage(msg('m1', 'user', '我刚问的问题'))
    release({ messages: [msg('s1', 'assistant', '服务端旧回答')] })
    await pending

    const c = useConversationStore.getState().conversations.find((x) => x.id === 'A')
    // ⭐ 旧的在前 (更早), 新的在后 (更晚) —— 顺序不能反
    expect(c?.messages.map((m) => m.content)).toEqual(['服务端旧回答', '我刚问的问题'])
  })

  it('⭐⭐ 合并按 id 去重 (同一轮不会既本地又服务端各一份)', async () => {
    const { release } = startFetchInFlight()

    useConversationStore.setState({
      conversations: [conv('A')],
      activeConversationId: 'A',
    })

    const pending = useConversationStore.getState().fetchMessages('A')
    useConversationStore.getState().addMessage(msg('s1', 'assistant', '服务端旧回答'))
    // ⭐ 服务端快照里**已经有**这条 (id 相同) ⇒ 合并时不许出现两份
    release({ messages: [msg('s1', 'assistant', '服务端旧回答')] })
    await pending

    const c = useConversationStore.getState().conversations.find((x) => x.id === 'A')
    expect(c?.messages.map((m) => m.content)).toEqual(['服务端旧回答'])
  })

  it('⭐ 没有竞态时行为不变 (历史照原样载入, 不多不少)', async () => {
    mockedGetConversation.mockResolvedValueOnce({
      messages: [msg('s1', 'user', '旧问题'), msg('s2', 'assistant', '旧回答')],
    })

    useConversationStore.setState({
      conversations: [conv('A')],
      activeConversationId: 'A',
    })

    await useConversationStore.getState().fetchMessages('A')

    const c = useConversationStore.getState().conversations.find((x) => x.id === 'A')
    expect(c?.messages.map((m) => m.content)).toEqual(['旧问题', '旧回答'])
  })
})
