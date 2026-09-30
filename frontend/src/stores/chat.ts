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
import { createStreamBuffer, type StreamBuffer } from './streamBuffer'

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
  /**
   * 角色色 — 后端 ROLE_MAP 早就备好了 (chat.py 的 ROLE_MAP[].color),
   * `role` 事件也一直在下发 data.color, 但前端此前只取 name/badge 把它丢了。
   *
   * ⚠️ 这些是**亮色版**色值 (#2563eb 等), 暗色模式下不能直接当文字色用 ——
   *   链路带只用它做 2px 竖条 + 低透明度底, 靠 CSS 透明度与深背景混合,
   *   文字仍走 --text-primary/--text-secondary token 保证对比度。
   */
  color?: string
}

/**
 * Phase 4 引用溯源: 检索 chunk 来源 (后端 sources 事件下发)
 *
 * ⭐ docId: 归属的导入文档 id, 用于点击来源跳转到知识库对应行。
 *   FAQ / 图谱 / 外部源(WeKnora/MCP)没有本项目文档概念, 后端下发空串 ——
 *   空串即"不可跳转", 前端渲染成纯文本而不是假链接。
 */
export interface SourceItem {
  title: string
  source: string
  score: number
  docId?: string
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
  /** 切换会话时清掉上一会话遗留的瞬时态 (转交卡片/思考指示) */
  resetTransient: () => void
}

function generateMsgId(): string {
  return `msg_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

// AbortController 不放 zustand state (非序列化对象), 模块级单例即可
// (同一时刻至多一个流式请求在跑)
let activeAbort: AbortController | null = null

/**
 * ⭐ 打字机缓冲 (模块级单例, 与 activeAbort 同一时刻至多一个)
 *
 * token 事件**不直接写 React state**, 而是先进缓冲, 由 rAF 匀速放出。
 * 详见 streamBuffer.ts 的注释 —— 实测后端 283 字/秒 vs 人读 5~8 字/秒,
 * 直接逐 token setState 既得不到打字机效果, 又会让 XMarkdown 对整篇
 * 回答重解析 207 次导致掉帧。
 *
 * ⚠️ 换会话/重发前必须 reset(): 上一轮的残留若继续 rAF 放, 会把旧回答
 *   的尾巴追加到**新会话**最后一条消息上。
 */
let activeBuffer: StreamBuffer | null = null

/** 把缓冲内容写入当前 assistant 气泡 */
function emitToBubble(text: string) {
  if (text) {
    useConversationStore.getState().appendToLastMessage(text)
  }
}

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
        // ⭐ color 必须透传: 后端 ROLE_MAP 每个角色都备了色值, 链路带靠它
        //   给 6 个角色各自的身份标识。此前只取 name/badge, 等于把后端
        //   算好的信息扔掉了 (功能做了但数据没用上, 且不会报错)。
        set({
          currentRole: {
            name: data.role,
            badge: data.badge,
            color: data.color,
          },
        })
        break

      case 'thinking_end':
        break

      case 'token':
        // ⚠️ 不能直接 appendToLastMessage: 见 activeBuffer 注释。
        //   没有缓冲 (如测试直接调 handleSSEEvent) 时回退到直写。
        if (activeBuffer) {
          activeBuffer.push(data.content)
        } else {
          useConversationStore.getState().appendToLastMessage(data.content)
        }
        break

      case 'replace':
        // Phase 1: safety 层改写了回答 (脱敏/转人工) — 整体替换而非追加
        // ⭐ 必须先丢缓冲: 缓冲里还压着改写前的 token, 不清的话会在
        //   替换后的新内容**后面**继续冒出来, 正文变成两段拼接的乱码。
        if (activeBuffer) {
          activeBuffer.reset()
        }
        useConversationStore.getState().replaceLastMessage(data.content)
        break

      case 'sources':
        // Phase 4 引用溯源: 检索 chunk 来源 (引用角标 + 来源卡片)
        // ⚠️ snake_case → camelCase: 后端下发 doc_id, 前端一律用 docId。
        //   直接透传会让 docId 恒为 undefined, 来源全都渲染成不可点的纯文本
        //   —— 表现为"功能做了但点不动", 而且没有任何报错。
        set({
          sources: ((data.sources || []) as any[]).map((s) => ({
            title: s?.title ?? '',
            source: s?.source ?? '',
            score: Number(s?.score ?? 0),
            docId: s?.doc_id || undefined,
          })),
        })
        break

      case 'interrupt':
        // Phase 3 HITL: 诊断暂停门 interrupt() — 追问上屏, 用户直接回复
        // 即可续跑 (后端检测挂起态, 下一轮走 Command(resume))
        // ⭐ 先冲刷缓冲: 图挂起时可能还有 token 没放完, 不冲刷的话追问会
        //   插到半截回答中间 (追问在答案前面, 语义就乱了)。
        if (activeBuffer) {
          activeBuffer.abort(() => {})
        }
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
        // ⚠️ 下面这四个 `|| '字面量'` 是**兜底**, 不是真相源。
        //   此前热线 6000 / 工时在前端这里是第 3 份硬编码副本
        //   (后端 safety.py / fusion.py / chat.py 另有两份), 改热线要改四处,
        //   且已经漂移过一次。真值由后端从 DomainProfile 下发
        //   (chat.py 的 transfer 事件), 换领域时前端无需改动。
        set({
          transfer: {
            toAgent: data.to_agent || '',
            fromRole: data.from_role || '',
            reason: data.reason || '',
            hotline: data.hotline || '',
            hours: data.hours || '',
            at: Date.now(),
          },
        })
        break

      case 'error':
        // ⭐ 先丢缓冲: 出错后残留 token 继续冒出来会让 "[错误]" 前面多出
        //   半截回答, 用户以为答案是完整的。
        if (activeBuffer) {
          activeBuffer.reset()
        }
        set({ error: data.message })
        // 错误同时写进气泡，否则用户只看到"空白回答"
        useConversationStore.getState().appendToLastMessage(`\n\n[错误] ${data.message || '生成回答失败'}`)
        break
    }
  },

  // ⚠️ 会话切换时必须调用: transfer / thinkingNow 是**瞬时态**(只描述
  //   "刚刚这一轮发生了什么"), 不是会话数据。不清的话, 在 A 会话触发过转人工后
  //   切到 B 会话, B 的第一条 AI 消息上会挂着 A 的转交卡片 ——
  //   用户看到的是一个根本没发生过的转接动画。
  resetTransient: () => {
    set({ transfer: null, thinkingNow: null, thinkingSteps: [], sources: [], error: null })
  },

  sendMessage: async (content) => {
    const convStore = useConversationStore.getState()
    set({ error: null, thinkingSteps: [], thinkingNow: null, transfer: null })

    // ⚠️ 上一轮若有残留缓冲, 必须先清: 否则它的 rAF 会把旧内容追加到
    //   这一次新建的 assistant 气泡上 (用户点"停止"后立刻重发就会撞上)
    if (activeBuffer) {
      activeBuffer.reset()
      activeBuffer = null
    }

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

    // ⭐ 建打字机缓冲: token 进队列, 由 rAF 匀速放出 (见 streamBuffer.ts)
    activeBuffer = createStreamBuffer(emitToBubble)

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
      activeAbort = null
      // ⭐ 出错/中止时必须**先**处理缓冲, 再写气泡。
      //   顺序反了的话, 缓冲里残留的正文会在 "[错误]" 之后才放出来,
      //   用户看到的是"报错行 + 半截回答", 而不是完整的半截回答 + 报错行。
      const buf = activeBuffer
      activeBuffer = null
      if (buf) {
        // 中止时把已收到但没显示的内容补上(不丢字);
        // 真正的网络错误则丢弃 —— 半截回答本就不该展示。
        if (e?.name === 'AbortError') {
          buf.abort((rest) => emitToBubble(rest))
        } else {
          buf.reset()
        }
      }

      if (e?.name === 'AbortError') {
        // 用户主动停止: 不是错误, 气泡补一个标记即可
        useConversationStore.getState().appendToLastMessage('\n\n_[已停止生成]_')
      } else {
        set({ error: e.message || '发送失败，请重试' })
        convStore.appendToLastMessage(`\n\n[错误] ${e.message}`)
      }
      set({ isStreaming: false })
      return
    }

    // 流正常读完。⚠️ 这里**不能**直接 set({isStreaming:false}):
    //   缓冲里可能还压着几百字没放完(打字机速率本就慢于后端推送速率)。
    //   直接置 false 会在文字还在往下冒时就把"停止"按钮换掉、思考面板收起,
    //   表现为"生成完了却又突然多出一大段字"。
    //   正确做法: 交回缓冲, 匀速放完再收尾。
    activeAbort = null
    const buf = activeBuffer
    activeBuffer = null
    if (buf && buf.pending() > 0) {
      buf.end(() => set({ isStreaming: false }))
      return
    }
    set({ isStreaming: false })
  },

  stopGeneration: () => {
    // Phase 1: 停止生成 — abort fetch, 服务端感知断连后 SSE 生成器被 GC
    activeAbort?.abort()
    activeAbort = null

    // ⭐ 同时掐掉打字机缓冲。⚠️ 只 abort 网络不够: 缓冲里还压着已收到
    //   但尚未显示的 token, rAF 会继续把它们放进气泡 —— 用户明明点了
    //   停止, 字还在往下冒, 且这些字服务端已经认为发送完毕。
    //   abort() 会把残留一次性交回, 保证气泡内容与"已停止"一致。
    if (activeBuffer) {
      const buf = activeBuffer
      activeBuffer = null
      buf.abort((rest) => emitToBubble(rest))
    }
    set({ isStreaming: false })
  },
}))