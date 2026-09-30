/**
 * stores/conversation.ts — Zustand 对话历史状态
 *
 * 双通道同步策略:
 *   - 发送消息: 本地即时更新（乐观更新），后端在 SSE 完成后落库
 *   - 加载/删除: 走后端 API，刷新页面后历史不丢
 * 后端不可用时自动降级为纯本地模式
 */

import { create } from 'zustand'
import {
  getConversations,
  getConversation,
  deleteConversation as apiDeleteConversation,
  renameConversation as apiRenameConversation,
} from '../api/chat'

export interface Message {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: string
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count?: number
  messages: Message[]
  /**
   * ⭐ 会话归属 (2026-09-29): 侧栏据此分区显示"我的会话"与"其他用户"。
   * 后端 LEFT JOIN users 带出；孤儿会话(用户已删) owner_name 为 "(已删除用户)"。
   * 本地新建的会话没有这两个字段(undefined) —— 判定归属时要按"缺省即自己"处理。
   */
  owner_id?: string
  owner_name?: string
}

interface ConversationState {
  conversations: Conversation[]
  activeConversationId: string | null

  // 派生属性（通过 get() 计算而非存储）
  activeConversation: () => Conversation | null
  activeMessages: () => Message[]

  create: (title?: string) => Conversation
  setActive: (id: string) => void
  addMessage: (message: Message) => void
  appendToLastMessage: (content: string) => void
  replaceLastMessage: (content: string) => void
  truncateFrom: (messageId: string) => void
  /** 首屏加载 (替换) / 追加下一页, 依据是否传 append */
  loadFromServer: (append?: boolean) => Promise<void>
  /** ⭐ 侧栏滚动到底部时加载下一页 (2026-09-29 分页) */
  loadMore: () => Promise<void>
  fetchMessages: (id: string) => Promise<void>
  remove: (id: string) => Promise<void>
  rename: (id: string, title: string) => Promise<void>

  /** ⭐ 分页状态 (2026-09-29) */
  total: number
  hasMore: boolean
  loadingMore: boolean
}

function generateId(): string {
  return `conv_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

/** 每页会话数 — 与后端 list 接口默认 limit 一致 */
const PAGE_SIZE = 50

/**
 * 消息计数: 正文已载入时以正文为准, 否则用后端快照。
 *
 * ⭐ 这是"界面显示 N 条消息"的唯一取值口径 (TopBar 读它)。
 *   两种状态各有权威来源, 混用就会出现"显示与实际不符":
 *     · messages 非空 → 正文就是全部, 长度**必须**权威。
 *       否则拉列表时的旧快照会把刚发/刚截断的轮次盖掉, 计数只增不减。
 *     · messages 为空 → 正文尚未按需载入 (列表接口不返回正文),
 *       此时长度恒为 0, 只能信后端给的 message_count。
 *   所以是"二选一", 不是"谁存在用谁" —— 后写一个 ?? 就等于让旧快照
 *   在正文已载入后继续生效, 那正是本 bug 的形态。
 */
function resolveMessageCount(conv: Conversation): number {
  return conv.messages.length > 0 ? conv.messages.length : (conv.message_count ?? 0)
}

/**
 * 供 UI 读取会话消息数的**唯一口径**。
 *
 * ⚠️ 不要在组件里自己写 `messages.length` 或 `message_count`:
 *   loadFromServer 会把 messages 置空(列表接口不返回正文), 于是直接数长度
 *   在"刚启动/刚切会话"时恒为 0 —— 这就是用户报的"上方 0 条消息与实际不符"。
 *   也不要用 `message_count ?? messages.length`: 正文已载入后旧快照仍会生效,
 *   计数只增不减。必须交给这个函数按"正文优先、空则用快照"判断。
 */
export function getMessageCount(conv: Conversation | undefined | null): number {
  return conv ? resolveMessageCount(conv) : 0
}

export const useConversationStore = create<ConversationState>((set, get) => ({
  conversations: [],
  activeConversationId: null,
  // ⭐ 分页状态 (2026-09-29)
  total: 0,
  hasMore: false,
  loadingMore: false,

  // 派生属性：当前活跃会话对象
  activeConversation: () => {
    const state = get()
    return state.conversations.find((c) => c.id === state.activeConversationId) ?? null
  },

  // 派生属性：当前活跃会话的消息列表
  activeMessages: () => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    return conv?.messages ?? []
  },

  create: (title) => {
    const conv: Conversation = {
      id: generateId(),
      title: title || '新对话',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      messages: [],
    }
    set((state) => ({
      conversations: [conv, ...state.conversations],
      activeConversationId: conv.id,
      // 新建后列表多了一条, total 要跟着涨 —— 否则侧栏"共 N 条"与实际不符
      total: state.total + 1,
    }))
    return conv
  },

  setActive: (id) => {
    set({ activeConversationId: id })
  },

  addMessage: (message) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv) return

    const nextMessages = [...conv.messages, message]
    // ⭐ 同步计数: TopBar 的"X 条消息"读它。发消息后正文长度才是最新的,
    //   不更新的话计数会**停在 loadFromServer 的旧快照**(刷新才纠正) ——
    //   又一次"显示与实际不符"。
    const nextConv: Conversation = {
      ...conv,
      messages: nextMessages,
      updated_at: new Date().toISOString(),
      // 标题只在该会话还是占位标题时, 用首条用户消息自动命名
      title:
        conv.title === '新对话' && message.role === 'user'
          ? message.content.slice(0, 20) + (message.content.length > 20 ? '...' : '')
          : conv.title,
    }
    nextConv.message_count = resolveMessageCount(nextConv)

    set({ conversations: state.conversations.map((c) => (c === conv ? nextConv : c)) })
  },

  appendToLastMessage: (content) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv || conv.messages.length === 0) return
    const last = conv.messages[conv.messages.length - 1]
    if (last.role !== 'assistant') return

    // ⭐⚠️ 必须**不可变更新**: 原地改 last.content 会让 messages 数组引用不变,
    //   ChatWindow 里 `useConversationStore(s => conv?.messages)` 的 selector
    //   用 Object.is 比较, 引用不变 → 判定"没变" → 不重渲染 → 打字机不动。
    //   (流式期间每 token 都会走到这里, 所以这不是风格问题而是功能性问题。)
    const nextLast: Message = { ...last, content: last.content + content }
    const nextMessages = [...conv.messages.slice(0, -1), nextLast]
    const nextConv: Conversation = { ...conv, messages: nextMessages }

    set({
      conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
    })
  },

  replaceLastMessage: (content) => {
    // Phase 1 SSE replace 事件: safety 层改写回答 (脱敏/转人工) 时整体替换
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv || conv.messages.length === 0) return
    const last = conv.messages[conv.messages.length - 1]
    if (last.role !== 'assistant') return

    // 同样不可变 —— 理由见 appendToLastMessage
    const nextLast: Message = { ...last, content }
    const nextMessages = [...conv.messages.slice(0, -1), nextLast]
    const nextConv: Conversation = { ...conv, messages: nextMessages }

    set({
      conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
    })
  },

  truncateFrom: (messageId) => {
    // Phase 5 可控性: 截断式重新生成/消息编辑 — 删除该消息及其后所有消息。
    // 修复旧"重新生成"追加式重发污染上下文的问题 (重新生成 = 截断到
    // 目标用户消息之前 + 重发, 本地即时生效; 服务端历史在刷新后合并)。
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv) return
    const idx = conv.messages.findIndex((m) => m.id === messageId)
    if (idx < 0) return
    const nextMessages = conv.messages.slice(0, idx)
    // 截断后消息数变少, 必须同步计数, 否则只增不减
    const nextConv: Conversation = {
      ...conv,
      messages: nextMessages,
    }
    nextConv.message_count = resolveMessageCount(nextConv)
    set({
      conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
    })
  },

  loadFromServer: async (append = false) => {
    try {
      const state = get()
      const offset = append ? state.conversations.length : 0
      const data = await getConversations(PAGE_SIZE, offset)
      const incoming = (data.conversations ?? []).map((c: any) => ({ ...c, messages: [] }))
      const total = data.total ?? 0

      if (append) {
        // ⚠️ 追加必须走**不可变**更新: ChatWindow 用
        //   `useConversationStore(s => conv?.messages)` 订阅, Object.is 比较
        //   引用 —— 原地 push 会让 selector 认为"没变", 侧栏不刷新。
        set((s) => {
          // 去重: 后端按 updated_at 排序, 翻页期间若有新会话插入,
          // 两页可能出现同一条。重复 key 会让 React 列表渲染出错。
          const seen = new Set(s.conversations.map((c) => c.id))
          const fresh = incoming.filter((c: any) => !seen.has(c.id))
          return {
            conversations: [...s.conversations, ...fresh],
            total,
            hasMore: s.conversations.length + fresh.length < total,
          }
        })
        return
      }

      if (incoming.length) {
        set((state) => ({
          conversations: incoming,
          activeConversationId:
            state.activeConversationId || incoming[0]?.id || null,
          total,
          hasMore: incoming.length < total,
        }))
      } else {
        // 空列表也要同步 total/hasMore, 否则侧栏会以为"还有更多"而一直转圈
        set({ conversations: [], total: 0, hasMore: false })
      }
    } catch {
      console.warn('[Conversation] 后端不可用，使用本地模式')
    }
  },

  loadMore: async () => {
    const { hasMore, loadingMore, conversations } = get()
    // 并发保护: 滚动事件高频, 不加锁会连发多次请求导致重复条目
    if (!hasMore || loadingMore) return
    set({ loadingMore: true })
    try {
      await get().loadFromServer(true)
    } finally {
      set({ loadingMore: false })
    }
  },

  fetchMessages: async (id) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === id)
    if (!conv || conv.messages.length > 0) return
    try {
      const detail = await getConversation(id)
      const msgs = detail.messages ?? []
      // 正文载入后用**实际条数**回填 message_count。
      // ⚠️ 为什么必须回填: loadFromServer 的 message_count 是拉列表那一刻的
      //   快照, 而本会话在这期间可能刚发过消息。若不回填, TopBar 会显示
      //   旧快照数, 而气泡里渲染的却是 msgs.length 条 —— 又一次对不上。
      //   不可变更新(理由同 appendToLastMessage)。
      const nextConv: Conversation = {
        ...conv,
        messages: msgs,
        message_count: msgs.length,
      }
      set({
        conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
      })
    } catch {
      // 加载失败保持空列表
    }
  },

  remove: async (id) => {
    try {
      await apiDeleteConversation(id)
    } catch {
      // 后端删除失败，本地仍删除
    }
    set((state) => {
      const conversations = state.conversations.filter((c) => c.id !== id)
      let activeConversationId = state.activeConversationId
      if (activeConversationId === id) {
        activeConversationId = conversations[0]?.id || null
      }
      // ⚠️ total 只在实际删掉一条时才减 —— 后端删除失败时本地仍删,
      //   若无条件 -1 会把计数减到负数/与实际不符。
      const removed = conversations.length !== state.conversations.length
      const total = removed ? Math.max(0, state.total - 1) : state.total
      return {
        conversations,
        activeConversationId,
        total,
        // 删完之后可能刚好装得下全部了, hasMore 要跟着收口
        hasMore: conversations.length < total,
      }
    })
  },

  rename: async (id, title) => {
    try {
      await apiRenameConversation(id, title)
    } catch {
      // 后端重命名失败，本地仍更新
    }
    set((state) => ({
      conversations: state.conversations.map((c) =>
        c.id === id ? { ...c, title } : c,
      ),
    }))
  },
}))