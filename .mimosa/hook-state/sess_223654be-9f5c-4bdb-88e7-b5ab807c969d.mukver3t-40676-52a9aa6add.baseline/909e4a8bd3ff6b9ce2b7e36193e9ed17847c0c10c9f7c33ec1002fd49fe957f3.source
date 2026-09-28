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
  loadFromServer: () => Promise<void>
  fetchMessages: (id: string) => Promise<void>
  remove: (id: string) => Promise<void>
  rename: (id: string, title: string) => Promise<void>
}

function generateId(): string {
  return `conv_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

export const useConversationStore = create<ConversationState>((set, get) => ({
  conversations: [],
  activeConversationId: null,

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

    conv.messages.push(message)
    conv.updated_at = new Date().toISOString()
    if (conv.title === '新对话' && message.role === 'user') {
      conv.title = message.content.slice(0, 20) + (message.content.length > 20 ? '...' : '')
    }
    set({ conversations: [...state.conversations] })
  },

  appendToLastMessage: (content) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv || conv.messages.length === 0) return
    const last = conv.messages[conv.messages.length - 1]
    if (last.role === 'assistant') {
      last.content += content
      set({ conversations: [...state.conversations] })
    }
  },

  replaceLastMessage: (content) => {
    // Phase 1 SSE replace 事件: safety 层改写回答 (脱敏/转人工) 时整体替换
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv || conv.messages.length === 0) return
    const last = conv.messages[conv.messages.length - 1]
    if (last.role === 'assistant') {
      last.content = content
      set({ conversations: [...state.conversations] })
    }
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
    conv.messages = conv.messages.slice(0, idx)
    set({ conversations: [...state.conversations] })
  },

  loadFromServer: async () => {
    try {
      const data = await getConversations()
      if (data.conversations?.length) {
        const mapped = data.conversations.map((c: any) => ({ ...c, messages: [] }))
        set((state) => ({
          conversations: mapped,
          activeConversationId:
            state.activeConversationId || mapped[0]?.id || null,
        }))
      }
    } catch {
      console.warn('[Conversation] 后端不可用，使用本地模式')
    }
  },

  fetchMessages: async (id) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === id)
    if (!conv || conv.messages.length > 0) return
    try {
      const detail = await getConversation(id)
      conv.messages = detail.messages ?? []
      set({ conversations: [...state.conversations] })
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
      return { conversations, activeConversationId }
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