/**
 * ============================================================
 * stores/chatSseReducer.ts — SSE 事件 → 状态映射 (纯函数)
 * ============================================================
 *
 * ⭐ 为什么要把它从 chat.ts 里抽出来:
 *   1. **可测**。stores/chat.ts 顶部 import 了 @ant-design/x 的 XStream,
 *      在 jsdom 下加载整条 antd 模块链会撞上 antd 内部的 directory import
 *      ("Directory import 'antd/es/version' is not supported"), 任何
 *      直接 import 这个 store 的测试都跑不起来 —— 于是事件映射逻辑
 *      **无法被测试覆盖**。抽成无 antd 依赖的纯函数后, 它可以被真正测到。
 *   2. **纯**。这里只做"给定 state 与事件, 返回新 state 的哪几项要改",
 *      不碰流式缓冲、不碰会话 store、不碰 React。副作用全部留在 chat.ts。
 *
 * 边界: 只有**纯状态**事件走这里。token / replace / interrupt / error
 * 需要动打字机缓冲或写入消息列表, 仍由 chat.ts 处理 ——
 * 本模块对它们返回 null, 表示"我不处理"。
 */

import type {
  ActiveEmployee,
  ActionEvent,
  ApprovalRequest,
  ThinkingNow,
  ThinkingStep,
  AgentRole,
  SourceItem,
  TransferInfo,
} from './chat'

/** 本模块负责的那部分状态 */
export interface SseSlice {
  thinkingSteps: ThinkingStep[]
  thinkingNow: ThinkingNow | null
  currentRole: AgentRole
  sources: SourceItem[]
  /**
   * ⭐ 被截断未展示的来源条数 (2026-10-22, A-4)。
   *   后端 sources 事件下发 hidden —— 面板只显示 5 条却不说"还有 N 条",
   *   用户会以为那就是全部证据。
   */
  sourcesHidden: number
  /**
   * ⭐ 本轮对话的 trace run_id (2026-10-22, B-6)。
   *   后端 done 事件下发 → 前端据此提供「查看本次 trace」入口。
   */
  runId: string | null
  transfer: TransferInfo | null
  activeEmployee: ActiveEmployee | null
  actions: ActionEvent[]
  currentTool: string | null
  approvalRequest: ApprovalRequest | null
  taskId: string | null
  error: string | null
  /**
   * 用户主动停止生成的瞬时提示 (SPEC Phase 3-4 规范对齐:
   * 「生成终止后保留已生成内容, 清晰提示当前状态」)。
   * true = 本轮被停止, ChatWindow 据此渲染"已停止 + 重新生成"横幅;
   * 下一轮开始 / 切会话时随 TRANSIENT_RESET 清零。
   */
  stopNotice: boolean
}

/** 每轮开始 / 切换会话时清空的所有瞬时态。抽成常量以免两处漏改。 */
export const TRANSIENT_RESET = {
  transfer: null,
  thinkingNow: null,
  thinkingSteps: [],
  sources: [],
  sourcesHidden: 0,
  runId: null,
  error: null,
  stopNotice: false,
  activeEmployee: null,
  actions: [],
  currentTool: null,
  approvalRequest: null,
  taskId: null,
} as const satisfies Partial<SseSlice>

/**
 * 把一个 SSE 事件映射成状态补丁。
 *
 * @param state 当前状态(读取用, 不会被修改)
 * @param data  SSE 事件
 * @returns 要 set 的字段; null = "这个事件不归我管"
 */
export function reduceSseState(state: SseSlice, data: any): Partial<SseSlice> | null {
  switch (data.type) {
    case 'thinking_start':
      // ⚠️ 每一项都必须清。漏清任何一项的后果: 第二轮顶着第一轮的员工头像
      // 与"等审批"横幅, 而那一轮其实早就结束了。
      // 两个键 TRANSIENT_RESET 里已经归零, 不要再写一遍
        return { ...TRANSIENT_RESET }

    case 'reasoning':
      // ⭐ 动态单行"正在思考": 只保留最新一条, 不堆积
      //   (节点刚开始跑就推, 跑完由 step 事件接管)
      return { thinkingNow: { step: data.step, label: data.label, desc: data.desc } }

    case 'step': {
      const steps: ThinkingStep[] = [
        ...state.thinkingSteps,
        {
          step: data.step,
          label: data.label,
          desc: data.desc,
          status: 'done',
          data: data.data,
        },
      ]
      return {
        thinkingSteps: steps,
        // 节点已完成 → 单行指示交给步骤面板接管
        thinkingNow: state.thinkingNow?.step === data.step ? null : state.thinkingNow,
      }
    }

    case 'role':
      // ⭐ color 必须透传: 后端 ROLE_MAP 每个角色都备了色值, 链路带靠它
      //   给 6 个角色各自的身份标识。此前只取 name/badge, 等于把后端算好的
      //   信息扔掉了(功能做了但数据没用上, 且不会报错)。
      return {
        currentRole: { name: data.role, badge: data.badge, color: data.color },
      }

    case 'sources':
      // ⚠️ snake_case → camelCase: 后端下发 doc_id, 前端一律用 docId。
      //   直接透传会让 docId 恒为 undefined, 来源全都渲染成不可点的纯文本
      //   —— 表现为"功能做了但点不动", 而且没有任何报错。
      // ⚠️ 必须**显式列字段**而不是 { ...s, docId: s.doc_id }:
      //   score 需要兜底 0(Number(s?.score ?? 0)), 展开写法会让 undefined
      //   直接进 UI。
      // ⭐ index 是**后端给的引用编号** (= 答案里的 [n]) —— 前端照着渲染,
      //   绝不用数组下标自己编号 (2026-10-22, 缺陷 A-4)。
      return {
        sources: ((data.sources || []) as any[]).map((s) => ({
          title: s?.title ?? '',
          source: s?.source ?? '',
          score: Number(s?.score ?? 0),
          // FAQ / 图谱 / 外部源没有本项目文档概念 → undefined 而非空串:
          // 空串是 falsy, 两者都能"不跳转", 但 undefined 的语义更准
          // (是"没有这个字段", 不是"有个字段但是空的")
          docId: s?.doc_id || undefined,
          // 后端编号缺失时留 undefined, 前端据此**不渲染编号**而不是编一个
          index: typeof s?.index === 'number' ? s.index : undefined,
          cited: s?.cited === true,
        })),
        // 截断条数: 后端没下发就当 0 (没有未展示的条目)
        sourcesHidden: Number(data.hidden ?? 0) || 0,
      }

    case 'transfer':
      // ⚠️ 下面这些 `|| ''` 是**兜底**, 不是真相源。此前热线 6000 / 工时在前端
      //   是第 3 份硬编码副本(后端 safety.py / fusion.py / chat.py 另有两份),
      //   改热线要改四处且已漂移过一次。真值由后端从 DomainProfile 下发。
      // ⭐ 2026-10-30 批次 8-P: 响应时限也走这条路(sla_text)。
      //   此前转人工卡片**自己写死**了"紧急故障 15 分钟内响应" ⇒ 同一句承诺两个副本。
      //   ⇒ 拿不到就留空串(界面据此不显示时限), **不许**回落成一句写死的话。
      return {
        transfer: {
          toAgent: data.to_agent || '',
          fromRole: data.from_role || '',
          reason: data.reason || '',
          hotline: data.hotline || '',
          hours: data.hours || '',
          slaText: data.sla_text || '',
          at: Date.now(),
        },
      }

    // ── 前端重构 P3: 员工与动作事件 ──────────────────────────────────

    case 'employee':
      return {
        activeEmployee: {
          employeeId: data.employee_id ?? '',
          displayName: data.display_name ?? '',
          title: data.title ?? '',
          // avatar 缺失时回落到 employee_id, 保证头像一定有图可映射
          avatar: data.avatar ?? data.employee_id ?? '',
          // ⭐ status 不能丢: 后端在 step.data 与本事件里都下发忙闲,
          //   丢了头像就永远不亮忙碌点, 而"他在忙"是用户最想先知道的一件事。
          //   认不出来时按 undefined(不显示状态灯), 不猜。
          status: data.status === 'busy' || data.status === 'idle' ? data.status : undefined,
        },
      }

    case 'task':
      // ⭐ task_id 此前**从不**出现在任何事件里, 前端无法把一条对话和一个
      //   任务对上 —— 用户在对话里派了单, 切到任务台却找不到它。
      return data.task_id ? { taskId: data.task_id } : {}

    case 'tool_call':
      // READ 档: 只更新"正在调用"指示器, **不进流水**。
      //   只读动作通常占绝大多数, 逐条铺开会把真正需要人介入的那两档淹没。
      return { currentTool: data.tool_name ?? '' }

    case 'action': {
      const ev: ActionEvent = {
        actionId: data.action_id,
        toolName: data.tool_name ?? '',
        serverId: data.server_id ?? '',
        riskLevel: data.risk_level ?? '',
        status: data.status ?? '',
        argsPreview: data.args_preview ?? '',
        idempotencyKey: data.idempotency_key ?? '',
      }
      return {
        currentTool: null,
        actions: [...(state.actions ?? []), ev],
        // 后端所有事件都统一回传 task_id, 不必非得是 task 事件
        ...(data.task_id ? { taskId: data.task_id } : {}),
      }
    }

    case 'approval_required':
      // ⚠️ 这条流到这里就结束了(动作停在 WAITING_APPROVAL 时 chat 流随之
      //   终止), 所以"你批了"永远送不回来 —— 结果由轮询感知, 不是漏做。
      return {
        currentTool: null,
        approvalRequest: {
          actionId: data.action_id,
          toolName: data.tool_name ?? '',
          riskLevel: data.risk_level ?? '',
          requestedBy: data.requested_by ?? '',
          at: Date.now(),
        },
        ...(data.task_id ? { taskId: data.task_id } : {}),
      }

    // 这些要么无状态变化, 要么归 chat.ts 处理(需要动缓冲/会话)
    case 'thinking_end':
    case 'safety':
    case 'token':
    case 'replace':
    case 'interrupt':
    case 'error':
      return null

    // ⭐ done: 记下本轮 run_id (2026-10-22, B-6)。
    //   后端此前**不**下发 run_id, 于是前端无法把"这次对话"与
    //   /api/traces/{run_id} 里的 span 对上 —— 库里有数据, 却没人能查到。
    //
    // ⚠️ **没有 run_id 时返回 null 而不是 { runId: null }**:
    //   空补丁会顶掉"这个事件不需要状态变更"的语义 ——
    //   既有的"需要副作用的事件一律返回 null"那条不变量就名存实亡了。
    //   真的没有 run_id 时保持原值即可(下一轮 thinking_start 会清)。
    case 'done':
      return data.run_id ? { runId: data.run_id } : null

    default:
      // ⭐ 未知事件不抛: 后端加新事件不该让整条前端流挂掉
      return null
  }
}
