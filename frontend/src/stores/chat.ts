/**
 * ================================================================
 * chat.ts — 聊天状态管理
 * ================================================================
 *
 * 管理 SSE 流式通信、思考步骤跟踪、当前角色跟踪
 *
 * SSE 事件类型:
 *   thinking_start  — 开始思考，前端展开思考面板
 *   step            — 某个 Agent 节点完成（label/desc/data）
 *   role            — 意图识别后切换客服角色
 *   thinking_end    — 思考结束，收起思考面板
 *   token           — 最终回答的文本片段
 *   done            — 回答完成
 *   safety          — 安全合规信息
 *   error           — 错误
 */

import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useConversationStore, type Message } from './conversation'

/** 思考步骤 */
export interface ThinkingStep {
  step: string
  label: string
  desc: string
  status: 'done'
  data?: Record<string, any>
}

/** 客服角色 */
export interface AgentRole {
  name: string
  badge: string
  color: string
}

export const useChatStore = defineStore('chat', () => {
  // ========== 状态 ==========
  const isStreaming = ref(false)
  const isThinking = ref(false)
  const error = ref<string | null>(null)
  const lastSafetyEvent = ref<any>(null)

  /** 思考步骤列表 */
  const thinkingSteps = ref<ThinkingStep[]>([])

  /** 当前客服角色（默认机器人，意图识别后切换） */
  const currentRole = ref<AgentRole>({
    name: '机器人',
    badge: '机',
    color: '#7c3aed',
  })

  const conversationStore = useConversationStore()

  /** 生成消息 ID */
  function generateMsgId(): string {
    return `msg_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  }

  /** 重置思考状态（每次新消息前调用） */
  function resetThinking() {
    thinkingSteps.value = []
    isThinking.value = false
  }

  /**
   * 发送消息并通过 SSE 接收流式响应
   */
  async function sendMessage(content: string) {
    error.value = null
    resetThinking()

    if (!conversationStore.activeConversation) {
      conversationStore.create()
    }

    const convId = conversationStore.activeConversationId!

    // 用户消息立即上屏
    const userMsg: Message = {
      id: generateMsgId(),
      role: 'user',
      content,
      created_at: new Date().toISOString(),
    }
    conversationStore.addMessage(userMsg)

    // assistant 占位
    const assistantMsg: Message = {
      id: generateMsgId(),
      role: 'assistant',
      content: '',
      created_at: new Date().toISOString(),
    }
    conversationStore.addMessage(assistantMsg)

    isStreaming.value = true

    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: content, conversation_id: convId }),
      })

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}))
        throw new Error(errData.error?.message || `请求失败 (${response.status})`)
      }

      const reader = response.body!.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()

        if (done) {
          // 处理缓冲区中残留的最后一行
          if (buffer.trim() && buffer.startsWith('data: ')) {
            handleSSEEvent(buffer.slice(6))
          }
          break
        }

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const data = JSON.parse(line.slice(6))
              handleSSEEvent(data)
            } catch {
              // 忽略解析失败的行
            }
          }
        }
      }
    } catch (e: any) {
      error.value = e.message || '发送失败，请重试'
      conversationStore.appendToLastMessage(`\n\n[错误] ${error.value}`)
    } finally {
      isStreaming.value = false
      isThinking.value = false
    }
  }

  /** 处理单条 SSE 事件 */
  function handleSSEEvent(data: any) {
    switch (data.type) {
      case 'thinking_start':
        isThinking.value = true
        thinkingSteps.value = []
        break

      case 'step':
        thinkingSteps.value.push({
          step: data.step,
          label: data.label,
          desc: data.desc,
          status: 'done',
          data: data.data,
        })
        break

      case 'role':
        currentRole.value = {
          name: data.role,
          badge: data.badge,
          color: data.color,
        }
        break

      case 'thinking_end':
        isThinking.value = false
        break

      case 'token':
        conversationStore.appendToLastMessage(data.content)
        break

      case 'done':
        break

      case 'safety':
        lastSafetyEvent.value = data
        break

      case 'error':
        error.value = data.message
        break
    }
  }

  return {
    isStreaming,
    isThinking,
    error,
    lastSafetyEvent,
    thinkingSteps,
    currentRole,
    sendMessage,
    resetThinking,
  }
})