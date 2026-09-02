/**
 * stores/chat.ts — Zustand 聊天状态
 *
 * SSE 事件处理 + 思考步骤跟踪 + 角色跟踪
 *
 * Pinia → Zustand 映射:
 *   ref(value).value = x  →  set({ field: x })
 *   computed              →  useChatStore(selector) 或 get()
 *   action                →  function in create()
 *
 * SSE 事件: thinking_start / step / role / thinking_end / token / done / safety / error
 */

import { create } from 'zustand'
import { useConversationStore, type Message } from './conversation'

export interface ThinkingStep {
  step: string
  label: string
  desc: string
  status: 'done'
  data?: Record<string, any>
}

export interface AgentRole {
  name: string
  badge: string
  color: string
}

interface ChatState {
  isStreaming: boolean
  isThinking: boolean
  error: string | null
  lastSafetyEvent: any | null
  thinkingSteps: ThinkingStep[]
  currentRole: AgentRole

  sendMessage: (content: string) => Promise<void>
  resetThinking: () => void
  handleSSEEvent: (data: any) => void
}

function generateMsgId(): string {
  return `msg_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

export const useChatStore = create<ChatState>((set, get) => ({
  isStreaming: false,
  isThinking: false,
  error: null,
  lastSafetyEvent: null,
  thinkingSteps: [],
  currentRole: {
    name: '小助手',
    badge: '助',
    color: '#7c3aed',
  },

  resetThinking: () => {
    set({ thinkingSteps: [], isThinking: false })
  },

  handleSSEEvent: (data) => {
    switch (data.type) {
      case 'thinking_start':
        set({ isThinking: true, thinkingSteps: [] })
        break

      case 'step':
        set((state) => ({
          thinkingSteps: [
            ...state.thinkingSteps,
            {
              step: data.step,
              label: data.label,
              desc: data.desc,
              status: 'done',
              data: data.data,
            },
          ],
        }))
        break

      case 'role':
        set({
          currentRole: {
            name: data.role,
            badge: data.badge,
            color: data.color,
          },
        })
        break

      case 'thinking_end':
        set({ isThinking: false })
        break

      case 'token':
        useConversationStore.getState().appendToLastMessage(data.content)
        break

      case 'done':
        break

      case 'safety':
        set({ lastSafetyEvent: data })
        break

      case 'error':
        set({ error: data.message })
        // 错误同时写进气泡，否则用户只看到"空白回答"
        useConversationStore.getState().appendToLastMessage(`\n\n[错误] ${data.message || '生成回答失败'}`)
        break
    }
  },

  sendMessage: async (content) => {
    const convStore = useConversationStore.getState()
    set({ error: null })
    get().resetThinking()

    if (!convStore.activeConversation) {
      convStore.create()
    }

    // Zustand 闭包陷阱: convStore 是调用前的快照，create() 之后必须
    // 重新读取状态，否则 activeConversationId 还是 null → 发给后端
    // 的 conversation_id 为 null → FastAPI str 校验失败 → 422
    const convId = useConversationStore.getState().activeConversationId || ''

    // 用户消息立即上屏
    const userMsg: Message = {
      id: generateMsgId(),
      role: 'user',
      content,
      created_at: new Date().toISOString(),
    }
    convStore.addMessage(userMsg)

    // assistant 占位
    const assistantMsg: Message = {
      id: generateMsgId(),
      role: 'assistant',
      content: '',
      created_at: new Date().toISOString(),
    }
    convStore.addMessage(assistantMsg)

    set({ isStreaming: true })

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
      const handleEvent = get().handleSSEEvent

      while (true) {
        const { done, value } = await reader.read()

        if (done) {
          // 处理缓冲区残留
          if (buffer.trim() && buffer.startsWith('data: ')) {
            try {
              handleEvent(JSON.parse(buffer.slice(6)))
            } catch { /* ignore */ }
          }
          break
        }

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              handleEvent(JSON.parse(line.slice(6)))
            } catch { /* ignore */ }
          }
        }
      }
    } catch (e: any) {
      set({ error: e.message || '发送失败，请重试' })
      convStore.appendToLastMessage(`\n\n[错误] ${e.message}`)
    } finally {
      set({ isStreaming: false, isThinking: false })
    }
  },
}))