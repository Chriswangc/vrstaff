/**
 * stores/chat.ts — 多轮记忆支持（v2 upgrade）+ auth SSE 调用
 *
 * sendMessage 用 fetchStream (api/client.ts) — SSE 流式响应的 token 走
 * Authorization header (2026-11-04 起; 旧 "?token=" query 传递已删除,
 * 它会把 token 泄进访问日志 —— 见 client.ts fetchStream 的注释).
 */

import { create } from 'zustand'
import { fetchStream } from '../api/client'
import { useConversationStore, type Message } from './conversation'
import { createStreamBuffer, type StreamBuffer } from './streamBuffer'
import { reduceSseState, TRANSIENT_RESET } from './chatSseReducer'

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
 *
 * ⭐ index: **后端给的引用编号** (= 答案正文里的 [n])。
 *   2026-10-22 之前前端是用数组下标自己编号的 (i + 1) —— 于是答案引用
 *   [7] 时面板上只有 [1]..[5], 用户点不到依据。现在前端**只渲染后端
 *   下发的 index**, 编号规则只有后端一份 (app/retrieval/context_index.py)。
 */
export interface SourceItem {
  title: string
  source: string
  score: number
  docId?: string
  /** 后端编号 (= 答案里的 [n]); 缺失时前端不渲染编号而不是编一个 */
  index?: number
  /** 答案是否引用了这一条 (后端按"被引用的优先入选"规则标记) */
  cited?: boolean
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
 * 员工身份 (后端 employee 事件 / 员工节点的 step.data)
 *
 * ⭐ 为什么要有它: 在此之前, 对话流里**完全认不出是哪个员工在干活** ——
 *   step 事件只带节点名 `hr_assistant_employee`, 前端把它直接当标签显示。
 *   "以虚拟员工为核心"的产品叙事, 首先要求流里能看见人。
 */
export interface ActiveEmployee {
  employeeId: string
  displayName: string
  title: string
  avatar: string
  /** 忙闲。认不出来时是 undefined —— 组件据此不显示状态灯, 不猜 */
  status?: 'busy' | 'idle'
}

/**
 * 动作事件 (后端 action / tool_call 事件, 前端重构 P3)
 *
 * ⭐ READ 档只发 tool_call 且**不带 args**: 只读动作通常占绝大多数,
 *   逐条铺开会把真正需要人介入的 EXTERNAL/DESTRUCTIVE 淹没掉。
 *   tool_call 只用于驱动"正在调用 X"的指示器。
 */
export interface ActionEvent {
  actionId?: number
  toolName: string
  serverId: string
  riskLevel: string
  status: string
  argsPreview?: string
  idempotencyKey?: string
}

/**
 * 审批请求 (后端 approval_required 事件)
 *
 * ⭐ 这条流到这里就结束了 —— 动作停在 WAITING_APPROVAL 时 chat 流随之终止,
 *   所以"你批了"永远送不回来。**结果由轮询感知**(store.decide 后刷审批
 *   与任务), 不是漏做。批准后的重放由后端 resume_after_decision 驱动。
 */
export interface ApprovalRequest {
  actionId?: number
  toolName: string
  riskLevel: string
  requestedBy: string
  at: number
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
  /**
   * ⭐ 响应时限 (2026-10-30 批次 8-P) —— 由后端从 DomainProfile 下发。
   * 空串 = 后端没承诺时限 ⇒ 界面**不显示**这一项
   * (不许回落成一句前端自己写死的话: 那是第二份真相源, 改 profile 只改得到一半)。
   */
  slaText?: string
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
  /**
   * ⭐ 被截断未展示的来源条数 (2026-10-22)。
   *   面板只显示 5 条却不说"还有 N 条", 用户会以为那就是全部证据。
   *   后端 sources 事件下发 hidden, 这里只做搬运。
   */
  sourcesHidden: number
  /**
   * ⭐ 本轮对话的 trace run_id (2026-10-22, B-6)。
   *   后端 done 事件下发 → 前端据此提供「查看本次 trace」入口。
   *   空串 = 本轮没有 trace (测试替身 / 后端未挂 handler)。
   */
  runId: string | null
  /** 转人工状态 (null = 未转交); 转交后用于渲染转交动画卡片 */
  transfer: TransferInfo | null
  /** 本轮是否被用户主动停止 (瞬时态; 渲染"已停止 + 重新生成"横幅) */
  stopNotice: boolean
  /**
   * 当前受理的员工。
   * ⭐ 由 `employee` 事件写入（切片 4 · 4-9 恢复）: 后端在内核**换身份**时
   *   下发（`handoff_to: chief` ⇒ 空 id ⇒ 这里回到 null = 走主管）。
   */
  activeEmployee: ActiveEmployee | null
  /** 动作流水 (action / tool_call 事件), 按发生顺序追加 */
  actions: ActionEvent[]
  /** 当前正在调用的工具名 (READ 档只更新这个指示器) */
  currentTool: string | null
  /** 待人工审批的动作; 非 null 时对话区显示"等人工确认" */
  approvalRequest: ApprovalRequest | null
  /** 本轮关联的任务 id (后端 task_id 回传); 用于把对话与任务台对上 */
  taskId: string | null

  sendMessage: (content: string, opts?: { employeeId?: string }) => Promise<void>
  stopGeneration: () => void
  /**
   * ⭐⭐⭐ 8-V: 切走会话时中止正在跑的流 (D1) —— 见实现处的说明。
   */
  abortOnSwitch: () => void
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

/**
 * ⭐⭐⭐ 8-V: **当前这一轮流式请求归属的会话 id** (模块级单例)。
 *
 * 为什么必须有它 (这是 D1「切会话不终止流 ⇒ A 的回答写进 B」的根因):
 *   缓冲的 emit 回调原先调用 `appendToLastMessage`, 而那个动作的落点是
 *   **写入时刻的当前选中会话** ⇒ 用户在生成途中切到 B, 这一轮剩下的
 *   token 就追加到了 **B** 的最后一条消息上:
 *     · A 的回答被截断在切换那一刻 (A 丢答案)
 *     · B 的气泡里混进 A 的字 (内容污染)
 *
 * ⭐ 落点因此必须由"**发起这一轮时**的会话 id"决定 —— 它在这一轮里是常量。
 *   而 SSE 事件**本身携带 conversation_id** (后端每个 token 事件都带)
 *   ⇒ 但那要求每个消费点都记得传, 漏一个就退回旧行为
 *   ⇒ 这里用模块级常量兜住: 建缓冲时把它**闭包捕获**进去
 *     (见 sendMessage 里的 createStreamBuffer 调用) ⇒ 漏传也不影响。
 *
 * ⚠️ 为什么不清零: "流结束但缓冲还在排空"的那段时间里 emit 仍会触发 ——
 *   此刻若已被清零, 尾部文字就会落回"当前选中会话" ⇒ 又写串了。
 *   ⇒ 它在**下一轮开始**时被覆盖即可。
 */
let activeConvId: string | null = null

/**
 * ⭐⭐⭐ 8-V: 本次中止的**原因** —— 'stop'(用户按停止) | 'switch'(切走会话)。
 *
 * 为什么必须区分: 两条路径都会让 fetch 抛 AbortError, 而 AbortError 的
 * catch 分支会做两件**带界面语义**的事:
 *   ① 往气泡里追加 '[已停止生成]' 标记
 *   ② 置 stopNotice (驱动 ChatWindow 的「已停止 + 重新生成」横幅)
 * 而 stopNotice 是**全局瞬时态**, 不是按会话的 ⇒
 *   · 用户按停止: 当前就在这一轮所在的会话 ⇒ 横幅显示正确。
 *   · ⭐ 用户切走: 当前已经在**别的**会话 ⇒ 在那边弹「已停止生成 + 重新生成」
 *     是在说一件**根本没发生在那条会话上**的事 (说谎)。
 * ⇒ 切走时只把标记写进**这一轮自己的那条会话**, 不置横幅。
 */
type AbortKind = 'stop' | 'switch'
let abortKind: AbortKind | null = null

/** 把缓冲内容写入**指定会话**的 assistant 气泡 */
function emitToBubbleTo(convId: string, text: string) {
  if (text && convId) {
    useConversationStore.getState().appendToMessageOf(convId, text)
  }
}

/**
 * ⭐⭐⭐ 8-V: 本轮写入的**目标会话 id**。
 *
 * 口径只有一条: **这一轮归属的会话** (activeConvId) —— 它在整轮里是常量。
 * ⚠️ 唯一的兜底: activeConvId 为空 ⇒ 回落到"当前选中会话"。
 *   什么时候会为空? 只有**从未发起过任何一轮**的时候
 *   (activeConvId 一旦被设置就不再清零 —— 因为"流结束但缓冲还在排空"
 *   那段时间 emit 仍会触发, 清零会让尾部文字落回当前会话 ⇒ 又写串了)。
 *   ⇒ 这个兜底保证"token 不丢字"(既有守卫钉的就是这条)。
 */
function writeTarget(): string {
  return activeConvId || useConversationStore.getState().activeConversationId || ''
}

/** 把缓冲内容写入**当前这一轮所属会话**的 assistant 气泡 */
function emitToBubble(text: string) {
  emitToBubbleTo(writeTarget(), text)
}

export const useChatStore = create<ChatState>((set, get) => ({
  isStreaming: false,
  error: null,
  thinkingSteps: [],
  thinkingNow: null,
  currentRole: {
    // ⚠️ 2026-12-08（切片 4 · 4-8）：**没有事件会写它**。
    //   后端 SSE 事件类型全集里**没有** `role`（旧编排退役时一起没了），
    //   ⇒ 这是一个**固定展示名**，不是"当前角色"。
    //   ⇒ 它必须与后端 `KERNEL_ROLE_NAME` 保持一致（后端在 done/interrupt
    //   事件里回传同一个名字）；哪天后端要下发真实角色，前端必须同时
    //   改 SSE 契约（见 backend/tests/test_sse_event_contract_guard.py）。
    name: '小助手',
    badge: '助',
  },
  sources: [],
  sourcesHidden: 0,
  runId: null,
  transfer: null,
  stopNotice: false,
  activeEmployee: null,
  actions: [],
  currentTool: null,
  approvalRequest: null,
  taskId: null,

  handleSSEEvent: (data) => {
    // ⭐ 纯状态事件交给 chatSseReducer —— 它是一个**无 antd 依赖的纯函数**,
    //   所以事件映射逻辑可以被真正测到(直接 import 本 store 会加载
    //   @ant-design/x, 在 jsdom 下撞上 antd 内部的 directory import 而跑不起来)。
    //   见 stores/chatSseReducer.ts 顶部的说明。
    const patch = reduceSseState(get(), data)
    if (patch) set(patch)

    // 以下事件需要副作用(打字机缓冲 / 写入消息列表), 留在本文件
    switch (data.type) {
      case 'token':
        if (activeBuffer) {
          activeBuffer.push(data.content)
        } else {
          // ⭐⭐⭐ 8-V: 落点用**这一轮所属的会话 id**, 不是当前选中会话
          //   (无缓冲 = 缓冲已被中止/清空 ⇒ 直接写)。
          useConversationStore.getState().appendToMessageOf(writeTarget(), data.content)
        }
        break

      case 'replace':
        // ⭐ 必须先丢缓冲: 缓冲里还压着改写前的 token, 不清的话会在
        //   替换后的新内容**后面**继续冒出来, 正文变成两段拼接的乱码。
        if (activeBuffer) {
          activeBuffer.reset()
        }
        // ⭐⭐ 8-V: replace 也必须落在这一轮所属的会话上
        //   (safety 层改写的是**这一轮**的回答, 不是当前选中会话的回答)。
        useConversationStore.getState().replaceMessageOf(writeTarget(), data.content)
        break

      case 'interrupt':
        // Phase 3 HITL: 诊断暂停门 interrupt() — 追问上屏, 用户直接回复
        // 即可续跑 (后端检测挂起态, 下一轮走 Command(resume))
        // ⭐ 先冲刷缓冲: 图挂起时可能还有 token 没放完, 不冲刷的话追问会
        //   插到半截回答中间 (追问在答案前面, 语义就乱了)。
        //   ⚠️ 用 abort 而不是 reset: abort 会把残余 token 冲出去,
        //   reset 只是丢弃 —— 丢弃会让用户以为自己说的话没被听到。
        //   ⚠️⭐ 2026-12-16 评审修复: 回调必须**真的把残余写回气泡** ——
        //   此前传 `() => {}` 把 abort 交回的残余直接丢了 (interrupt 到达时
        //   引擎按 1.5 字/帧排空远慢于 token 到达 ⇒ 已收到未显示的正文被截断)。
        if (activeBuffer) {
          activeBuffer.abort((rest) => emitToBubble(rest))
          activeBuffer = null
        }
        // ⭐⭐ 8-V: 追问落在**这一轮所属的会话**上 (同 token 的理由)。
        useConversationStore.getState().appendToMessageOf(writeTarget(), data.question || '')
        useConversationStore
          .getState()
          .appendToMessageOf(writeTarget(), '\n\n> 请直接回复上述信息，我将继续诊断。')
        // ⭐⭐ D-8: 图真的挂起了 ⇒ 把这条会话标成"等你补充"。
        //   后端列表接口也会带这个标记, 但那是**加载时**的快照 ——
        //   不在本地立刻置位, 侧栏徽标要等下次刷新才出现 = 徽标在骗人。
        //   ⚠️ 用事件里的 conversation_id 而不是 activeConversationId:
        //   工作台里问的问题可能落在**别的**会话上, 用当前选中会标错行。
        useConversationStore
          .getState()
          .setPending(String(data.conversation_id || ''), true)
        break

      case 'done':
        // ⭐⭐ D-8 的另一半: 这一轮**没有**挂起 ⇒ 清掉"等你补充"标记。
        //   `interrupted` 为真时走的是 interrupt 分支(那里置位), 这里不重复处理。
        if (!data.interrupted) {
          useConversationStore
            .getState()
            .setPending(String(data.conversation_id || ''), false)
        }
        break

      case 'error':
        // ⭐ 先丢缓冲: 出错后残留 token 继续冒出来会让 "[错误]" 前面多出半截回答。
        if (activeBuffer) {
          activeBuffer.reset()
        }
        set({ error: data.message })
        // ⭐⭐ 8-V: 错误行也落在这一轮所属的会话上 (同 token 的理由)。
        useConversationStore.getState().appendToMessageOf(
          writeTarget(),
          `\n\n[错误] ${data.message || '生成回答失败'}`,
        )
        break

      default:
        break
    }
  },

  // ⚠️ 会话切换时必须调用: transfer / thinkingNow 是**瞬时态**(只描述
  //   "刚刚这一轮发生了什么"), 不是会话数据。不清的话, 在 A 会话触发过转人工后
  //   切到 B 会话, B 的第一条 AI 消息上会挂着 A 的转交卡片 ——
  //   用户看到的是一个根本没发生过的转接动画。
  //   ⚠️ taskId 同样属于瞬时态: 它描述"本轮对话关联哪个任务", 换会话后
  //   留着旧 task_id 会让任务台高亮一个不相干的任务。
  resetTransient: () => {
    set({ ...TRANSIENT_RESET })
  },

  /**
   * ⭐⭐⭐ 8-V: **切走一个会话时中止正在跑的流** (D1 的另一半)。
   *
   * 为什么必须中止 (而不只是"把 token 写到正确的会话"):
   *   即便落点改对了 (token 回写 A), 用户切到 B 之后 **A 的那一轮还在跑**:
   *     · 后端仍在为 A 生成 (白烧算力, 且 A 的回答可能晚到几秒才出现)
   *     · 界面上 B 会显示"正在生成"状态 (isStreaming 是全局的) ⇒ **说谎**
   *     · 用户在 B 里发消息 ⇒ 新一轮与 A 的旧轮并发 ⇒ 缓冲/中止控制器互相踩
   *   ⇒ 切走 = 明确放弃这一轮 ⇒ 中止它是唯一诚实的语义。
   *
   * ⚠️ 为什么中止后**不清** activeConvId:
   *   abort 会把缓冲里残余的字冲回**这一轮所属的会话**(A) ——
   *   那是用户已经看见过的那半个回答, 不该丢。
   *   ⇒ activeConvId 必须**保持**指向 A, 直到下一轮开始。
   */
  abortOnSwitch: () => {
    // ⭐⭐⭐ 8-V: 标记中止原因 = 'switch' ⇒ catch 分支**不置** stopNotice
    //   (横幅是全局瞬时态, 在别的会话上弹「已停止生成」是说谎)。
    abortKind = 'switch'
    // ⭐ 中止网络 (fetch): 客户端断连后服务端的 SSE 生成器随之结束。
    activeAbort?.abort()
    activeAbort = null
    // ⭐ 冲掉缓冲: 只 abort 网络不够 —— 缓冲里还压着已收到但未显示的 token,
    //   rAF 会继续把它们放进气泡 ⇒ 切走后 A 的回答会**继续增长**。
    //   abort() 把残留一次性交回 ⇒ 落在 A 上(见 emitToBubble)。
    if (activeBuffer) {
      const buf = activeBuffer
      activeBuffer = null
      buf.abort((rest) => emitToBubble(rest))
    }
    // ⚠️ 不置 stopNotice: 那是"用户主动点了停止"的提示 (带"重新生成"入口),
    //   切走不是主动停止 ⇒ 不该在 B 的界面上弹"已停止生成 + 重新生成"。
    set({ isStreaming: false })
  },

  sendMessage: async (content, opts) => {
    const convStore = useConversationStore.getState()
    set({ ...TRANSIENT_RESET })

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

    // ⭐⭐⭐ 8-V: 记下**这一轮归属的会话 id** —— 这一轮内所有写入都以它为准。
    //   (用户中途切会话, token 仍回写到这一条, 不写进新选中的那条。)
    activeConvId = convId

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
    // ⭐⭐⭐ 8-V: 把**这一轮的 convId 闭包捕获**进 emit 回调 ——
    //   不读模块级 activeConvId。理由: 模块级变量会被**下一轮**覆盖,
    //   而这一轮的缓冲可能还在排空 ⇒ 读模块级会把上一轮的尾巴写到下一轮的会话里
    //   (那正是本条要修的病, 换个写法复现)。
    //   ⇒ 闭包捕获 = 这一轮的落点在它的整个生命周期里是**常量**。
    activeBuffer = createStreamBuffer((text) => emitToBubbleTo(convId, text))

    try {
      // SSE 流式: 用 fetchStream (api/client.ts), token 走 Authorization header
      // (2026-11-04 起, 见 client.ts fetchStream 的注释).
      activeAbort = new AbortController()
      const response = await fetchStream(
        '/chat',
        {
          message: content,
          conversation_id: convId,
          history,
          // ⭐ 员工工作台必须带上受理人。**不发这个字段 = 员工身份在 HTTP
          //   边界就丢了**: 后端拿不到"这是哪位员工"就只能走通用 Q&A,
          //   于是用户对着财务专员问"你能干什么", 收回来的是
          //   "我是企业内部知识库助手"。
          //   通用对话不传 → 后端走 create_initial_state(employee_id=""),
          //   每轮把受理人清空, 不会残留上一次的员工身份。
          ...(opts?.employeeId ? { employee_id: opts.employeeId } : {}),
        },
        activeAbort.signal,
      )

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}))
        throw new Error(errData.error?.message || `请求失败 (${response.status})`)
      }

      // ⭐⭐ 首次自动命名落库 (2026-10-29 浏览器级回归抓到的真实缺陷)。
      //   时机很关键: 后端在**响应头发出之前**就 ensure 出了这一行
      //   (chat.py 的 ensure_conversation 在 StreamingResponse 之前),
      //   所以此刻 PATCH 标题不会 404; 而在 addMessage 里立刻 PATCH 就一定 404
      //   (那时后端还没建这条会话)。
      //   ⇒ 效果: 用户给会话起的名字(首条消息前 20 字)刷新后**还在**,
      //     而不是打回占位名"新对话"。
      await useConversationStore.getState().flushPendingTitle(convId)

      // Phase 2: 用 XStream 替代手写 getReader + TextDecoder + buffer.split
      //
      // ⚠️ 这里用**动态** import 而非顶层 import, 是为了让本 store 能被测试直接
      //   import。顶层 import '@ant-design/x' 会把整条 antd 模块链拖进来, 而
      //   antd 内部 `antd/es/theme/useToken.js` 对 'antd/es/version' 的
      //   directory import 在 jsdom 下会被 Node 直接拒绝
      //   ("Directory import ... is not supported"), 于是**任何** import 本
      //   store 的测试都起不来。
      //   代价是真实存在的: 测不到 store, 就只能去测抽出来的纯 reducer ——
      //   而"reducer 全绿、组件根本不渲染"正是这次翻车的形态。
      //   XStream 只在这里用到, 动态 import 对已打包的模块无额外开销。
      const { XStream } = await import('@ant-design/x')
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
        // 用户主动停止: 不是错误。气泡补一个内容级标记 (留在消息里, 随历史
        // 持久), 同时置 stopNotice 驱动 ChatWindow 的"已停止 + 重新生成"横幅
        // (规范「确认｜生成过程」: 终止后保留已生成内容, 清晰提示当前状态)
        // ⭐⭐⭐ 8-V: 标记写在**这一轮所属的会话**上 (不是当前选中会话) ——
        //   切走中止时, 当前选中会话可能已经是 B ⇒ 标记会落到 B 里 (说谎)。
        //   ⚠️ 用**本轮的局部 convId** (闭包捕获) 而不是模块级 activeConvId:
        //   若用户已经切到 B 并发了新一轮, 模块级那个已被覆盖成 B 的 id
        //   ⇒ 标记会写进 B。局部变量不受影响。
        // ⭐⭐⭐ 8-V: 'switch' (切走) **不置** stopNotice ——
        //   横幅是全局瞬时态, 在别的会话上弹「已停止生成」是说谎。
        useConversationStore
          .getState()
          .appendToMessageOf(convId, '\n\n_[已停止生成]_')
        if (abortKind !== 'switch') {
          set({ stopNotice: true })
        }
        abortKind = null
      } else {
        set({ error: e.message || '发送失败，请重试' })
        convStore.appendToMessageOf(convId, `\n\n[错误] ${e.message}`)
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
    if (buf && buf.pending() > 0) {
      // ⚠️⭐ 2026-12-16 评审修复: 排空期间**不清** activeBuffer ——
      //   用户在这段时间点「停止」(stopGeneration) 必须还能掐掉这个缓冲;
      //   此前先置 null ⇒ stopGeneration 只看到 null ⇒ 界面弹"已停止"而字还在往下冒。
      //   排空回调里再清。
      buf.end(() => {
        if (activeBuffer === buf) activeBuffer = null
        set({ isStreaming: false })
      })
      return
    }
    activeBuffer = null
    set({ isStreaming: false })
  },

  stopGeneration: () => {
    // Phase 1: 停止生成 — abort fetch, 服务端感知断连后 SSE 生成器被 GC
    // ⭐⭐⭐ 8-V: 标记中止原因 = 'stop' ⇒ catch 分支会置 stopNotice 横幅
    //   (用户主动停止, 当前就在这一轮所在的会话 ⇒ 横幅显示正确)。
    abortKind = 'stop'
    activeAbort?.abort()
    activeAbort = null

    // ⭐ 同时掐掉打字机缓冲。⚠️ 只 abort 网络不够: 缓冲里还压着已收到
    //   但尚未显示的 token, rAF 会继续把它们放进气泡 —— 用户明明点了
    //   停止, 字还在往下冒, 且这些字服务端已经认为发送完毕。
    //   abort() 会把残留一次性交回, 保证气泡内容与"已停止"一致。
    //   ⭐ 8-V: 交回到**这一轮所属的会话** (emitToBubble 用 activeConvId)。
    if (activeBuffer) {
      const buf = activeBuffer
      activeBuffer = null
      buf.abort((rest) => emitToBubble(rest))
    }
    // ⚠️ stopGeneration 有两条路径到这里: (a) fetch 抛 AbortError 走上面的
    //   catch 分支置 stopNotice; (b) activeAbort 已是 null (流刚结束但缓冲
    //   还在放) 时 abort() 不抛错 —— 这里补置一次, 两条路径都有横幅。
    set({ isStreaming: false, stopNotice: true })
  },
}))