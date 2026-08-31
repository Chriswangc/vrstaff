/**
 * ================================================================
 * conversation.ts — 对话状态管理
 * ================================================================
 *
 * 管理对话列表、当前活跃对话、消息历史。
 * 双通道同步策略:
 *   - 发送消息: 本地即时更新（乐观更新），后端在 SSE 完成后落库
 *   - 加载/删除: 走后端 API，刷新页面后历史不丢
 * 后端不可用时自动降级为纯本地模式（demo 友好）
 */

import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import {
  getConversations,
  getConversation,
  deleteConversation as apiDeleteConversation,
} from '../api/chat'

/** 单条消息 */
export interface Message {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: string
}

/** 对话 */
export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count?: number
  messages: Message[]
}

export const useConversationStore = defineStore('conversation', () => {
  // ========== 状态 ==========
  const conversations = ref<Conversation[]>([])
  const activeConversationId = ref<string | null>(null)

  // ========== 计算属性 ==========

  /** 当前活跃对话 */
  const activeConversation = computed(() =>
    conversations.value.find((c) => c.id === activeConversationId.value) ?? null
  )

  /** 当前活跃对话的消息列表 */
  const activeMessages = computed(() =>
    activeConversation.value?.messages ?? []
  )

  // ========== 本地操作 ==========

  /** 生成唯一 ID */
  function generateId(): string {
    return `conv_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  }

  /** 创建新对话（本地优先，后端在首条消息时自动建行） */
  function create(title?: string): Conversation {
    const conv: Conversation = {
      id: generateId(),
      title: title || '新对话',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      messages: [],
    }
    conversations.value.unshift(conv)
    activeConversationId.value = conv.id
    return conv
  }

  /** 设置活跃对话 */
  function setActive(id: string) {
    activeConversationId.value = id
  }

  /** 添加消息到当前对话 */
  function addMessage(message: Message) {
    const conv = activeConversation.value
    if (!conv) return
    conv.messages.push(message)
    conv.updated_at = new Date().toISOString()
    // 自动用第一条用户消息作为标题
    if (conv.title === '新对话' && message.role === 'user') {
      conv.title =
        message.content.slice(0, 20) + (message.content.length > 20 ? '...' : '')
    }
  }

  /** 更新最后一条消息内容（用于流式追加） */
  function appendToLastMessage(content: string) {
    const conv = activeConversation.value
    if (!conv || conv.messages.length === 0) return
    const last = conv.messages[conv.messages.length - 1]
    if (last.role === 'assistant') {
      last.content += content
    }
  }

  // ========== 后端同步操作 ==========

  /**
   * 从后端加载对话列表（应用启动时调用）
   * 后端不可用时静默降级为本地模式
   */
  async function loadFromServer() {
    try {
      const data = await getConversations()
      if (data.conversations?.length) {
        // 后端列表映射为本地结构（messages 懒加载）
        conversations.value = data.conversations.map((c: any) => ({
          ...c,
          messages: [],
        }))
        // 没有活跃对话时默认选中最近的一个
        if (!activeConversationId.value) {
          activeConversationId.value = conversations.value[0].id
        }
      }
    } catch {
      // 后端不可用: 保持本地模式，不打断用户
      console.warn('[Conversation] 后端不可用，使用本地模式')
    }
  }

  /**
   * 按需加载某个对话的消息历史（切换对话时调用）
   * 已有消息则跳过（避免覆盖正在流式输出的内容）
   */
  async function fetchMessages(id: string) {
    const conv = conversations.value.find((c) => c.id === id)
    if (!conv || conv.messages.length > 0) return
    try {
      const detail = await getConversation(id)
      conv.messages = detail.messages ?? []
    } catch {
      // 加载失败保持空列表
    }
  }

  /** 删除对话（先删后端，成功与否都更新本地） */
  async function remove(id: string) {
    try {
      await apiDeleteConversation(id)
    } catch {
      // 后端删除失败（可能不存在或服务不可用），本地仍删除
    }
    const index = conversations.value.findIndex((c) => c.id === id)
    if (index !== -1) {
      conversations.value.splice(index, 1)
      if (activeConversationId.value === id) {
        activeConversationId.value = conversations.value[0]?.id ?? null
      }
    }
  }

  return {
    conversations,
    activeConversationId,
    activeConversation,
    activeMessages,
    create,
    setActive,
    addMessage,
    appendToLastMessage,
    loadFromServer,
    fetchMessages,
    remove,
  }
})