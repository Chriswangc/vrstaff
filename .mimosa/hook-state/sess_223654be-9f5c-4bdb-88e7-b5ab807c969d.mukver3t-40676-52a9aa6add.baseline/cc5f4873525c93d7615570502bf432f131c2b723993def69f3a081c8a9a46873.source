/**
 * stores/chat.ts — 多轮记忆支持（v2 upgrade）+ auth SSE 调用
 *
 * sendMessage 改用 fetchStream (api/client.ts) — SSE 流式响应走 ?token=
 * query 参数, 因 EventSource/fetch 流式读 body 时无法自定义 Authorization header.
 * 后端 deps.py 已支持 query token fallback.
 */

import { create } from 'zustand'
import { XStream } from '@ant-design/x'
import { fetchStream } from '../api/client'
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
}

/** Phase 4 引用溯源: 检索 chunk 来源 (后端 sources 事件下发) */
export interface SourceItem {
  title: string
  source: string
  score: number
}

/**
 * 动态单行"正在思考"指示 (后端 reasoning 事件)
 * ⭐ 只保留最新一条 —— 节点刚开始跑时推, 跑完由 step 事件接管并清空。
 *   与 thinkingSteps 的区别: 前者是"正在发生什么"的瞬时态, 后者是"已经发生了什么"。
 */
export interface ThinkingNow {
  step: string
  label: string
  desc: string
}

/**
 * 转人工事件 (后端 safety 层触发时下发)
 *
 * ⭐ 为什么需要独立事件, 而不是只靠 role 变化:
 *   safety 触发的转人工与"用户主动要求人工"是两回事 —— 前者 intent 仍是
 *   knowledge/business, 只是答案被判定为高风险/未解决。只靠 role 无法区分
 *   "答完了" 和 "转出去了", 前端也就无从播转交动画。
 */
export interface TransferInfo {
  toAgent: string
  fromRole: string
  reason: string
  hotline: string
  hours: string
  /** 动画开始时间戳, 用于计算已等待时长 */
  at: number
}

interface ChatState {
  isStreaming: boolean
  error: string | null
  thinkingSteps: ThinkingStep[]
  thinkingNow: ThinkingNow | null
  currentRole: AgentRole
  sources: SourceItem[]
  /** 转人工状态 (null = 未转交); 转交后用于渲染转交动画卡片 */
  transfer: TransferInfo | null

  sendMessage: (content: string) => Promise<void>
  stopGeneration: () => void
  handleSSEEvent: (data: any) => void
}

function generateMsgId(): string {
  return `msg_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

// AbortController 不放 zustand state (非序列化对象), 模块级单例即可
// (同一时刻至多一个流式请求在跑)
let activeAbort: AbortController | null = null

export const useChatStore = create<ChatState>((set, get) => ({
  isStreaming: false,
  error: null,
  thinkingSteps: [],
  thinkingNow: null,
  currentRole: {
    name: '小助手',
    badge: '助',
  },
  sources: [],
  transfer: null,

  handleSSEEvent: (data) => {
    switch (data.type) {
      case 'thinking_start':
        // ⚠️ 新一轮开始要清掉上一轮的转交状态, 否则动画会一直挂着
        set({ thinkingSteps: [], sources: [], thinkingNow: null, transfer: null })
        break

      // ⭐ 动态单行"正在思考": 只保留最新一条, 不堆积
      //   (节点刚开始跑就推, 跑完由 step 事件接管)
      case 'reasoning':
        set({ thinkingNow: { step: data.step, label: data.label, desc: data.desc } })
        break

      case 'step':
        set((state) => ({
          // 节点已完成 → 单行指示交给步骤面板接管
          thinkingNow: state.thinkingNow?.step === data.step ? null : state.thinkingNow,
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
          },
        })
        break

      case 'thinking_end':
        break

      case 'token':
        useConversationStore.getState().appendToLastMessage(data.content)
        break

      case 'replace':
        // Phase 1: safety 层改写了回答 (脱敏/转人工) — 整体替换而非追加
        useConversationStore.getState().replaceLastMessage(data.content)
        break

      case 'sources':
        // Phase 4 引用溯源: 检索 chunk 来源 (引用角标 + 来源卡片)
        set({ sources: (data.sources || []) as SourceItem[] })
        break

      case 'interrupt':
        // Phase 3 HITL: 诊断暂停门 interrupt() — 追问上屏, 用户直接回复
        // 即可续跑 (后端检测挂起态, 下一轮走 Command(resume))
        useConversationStore.getState().appendToLastMessage(data.question || '')
        useConversationStore
          .getState()
          .appendToLastMessage('\n\n> 请直接回复上述信息，我将继续诊断。')
        break

      case 'done':
        break

      case 'safety':
        // 安全事件: 写入 ThoughtChain extra (由 ChatWindow 通过 thinkingSteps 末项 data.disclaimer 读取)
        // 此处无需保存到 state
        break

      // ⭐ 转人工: 后端 safety 判定高风险 / 连续未解决时下发
      case 'transfer':
        set({
          transfer: {
            toAgent: data.to_agent || 'IT 服务台',
            fromRole: data.from_role || '',
            reason: data.reason || '',
            hotline: data.hotline || '6000',
            hours: data.hours || '工作时间 9:00-18:00',
            at: Date.now(),
          },
        })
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
    set({ error: null, thinkingSteps: [], thinkingNow: null, transfer: null })

    if (!convStore.activeConversation()) {
      convStore.create()
    }

    // Zustand 闭包陷阱: create() 后必须重新读状态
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

    // ============================================================
    // 多轮记忆：提取当前会话最近 10 条消息作为 history 传给后端
    // ============================================================
    // 重新读 store：addMessage 后 activeMessages 已包含刚加的 user+assistant 占位
    const currentMsgs = useConversationStore.getState().activeMessages() || []
    // 排除刚刚上屏的用户消息和 assistant 占位（最后两条），只取之前的历史
    const recentHistory = currentMsgs.slice(0, Math.max(0, currentMsgs.length - 2))
    const history = recentHistory
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.content }))

    try {
      // SSE 流式: 用 fetchStream (api/client.ts), token 走 query 参数,
      // 因 EventSource / 流式读 body 时无法设置 Authorization header.
      // 后端 deps._extract_bearer 已支持 ?token= fallback.
      activeAbort = new AbortController()
      const response = await fetchStream(
        '/chat',
        {
          message: content,
          conversation_id: convId,
          history,
        },
        activeAbort.signal,
      )

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}))
        throw new Error(errData.error?.message || `请求失败 (${response.status})`)
      }

      // Phase 2: 用 XStream 替代手写 getReader + TextDecoder + buffer.split
      for await (const chunk of XStream({ readableStream: response.body! })) {
        try {
          const data = JSON.parse(chunk.data)
          get().handleSSEEvent(data)
        } catch { /* ignore parse errors */ }
      }
    } catch (e: any) {
      if (e?.name === 'AbortError') {
        // 用户主动停止: 不是错误, 气泡补一个标记即可
        useConversationStore.getState().appendToLastMessage('\n\n_[已停止生成]_')
      } else {
        set({ error: e.message || '发送失败，请重试' })
        convStore.appendToLastMessage(`\n\n[错误] ${e.message}`)
      }
    } finally {
      activeAbort = null
      set({ isStreaming: false })
    }
  },

  stopGeneration: () => {
    // Phase 1: 停止生成 — abort fetch, 服务端感知断连后 SSE 生成器被 GC
    activeAbort?.abort()
    activeAbort = null
  },
}))