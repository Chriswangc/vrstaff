/**
 * api/autonomy.ts — 「自主运行」数据源（Super-agent 批次 6）
 *
 * 对应后端 backend/app/api/autonomy.py (GET /api/observability/autonomy)
 *          backend/app/api/settings.py (GET/PUT /api/settings)
 *
 * ⭐ 为什么单独一个 api 模块: 看门狗 / Trigger 漏斗 / 投机任务是"自主运行"
 *   机制自己的观测面, 与 trace(编排侧) 和 dashboard(业务侧) 的刷新节奏、
 *   语义都不同 —— 单独一个端点 + 单独一个 api 模块, 三块数据同源同时刻。
 *
 * ⭐ 降级契约 (spec §7): 本端点**恒 200**, 单源失败以 degraded=true 说真话
 *   (健康语义分界线: 部分失败的数据端点不用状态码)。前端对 degraded 的源
 *   必须显示「取不到」而不是把空数组/空对象渲染成"没有事件/漏斗全零"。
 */

import { request } from './client'

/** 看门狗事件（task_events 里 actor='watchdog' 的判罚行） */
export interface WatchdogEvent {
  task_id: string
  from_status: string
  to_status: string
  reason: string
  created_at: string
  title: string | null
  source: string | null
}

/**
 * ⭐⭐ Trigger 过滤漏斗（口径由后端 trigger_inbox.funnel_counts 决定, 前端不许自己算）。
 *
 * ⚠️⚠️ 2026-12-07 切片 3 · 规约决策 39：**机制已退役** ——
 *   Trigger 收件箱与 LLM 二筛整族退场（后端 `app/tasks/trigger_inbox.py` /
 *   `app/tasks/trigger_filter.py` 已删除）⇒ 后端返回的 trigger 段是
 *   `retired=true` + 理由 + **空漏斗** ⇒ 本类型只剩**历史形状**，
 *   前端**不许**再把桶值画成漏斗（那是「退役 / 取不到 / 0」三态里的一态，
 *   见 `AutonomyPanel.tsx` 的 `autonomy-trigger-retired` 分支）。
 *
 * ⚠️⚠️ 2026-11-19 批次 B3: **两个既有桶的取值口径被修正**（键名与类型不变, 值变了）:
 *
 *   ① `llm_accepted` = **二筛采纳**的行数 = 建成任务 + 建任务失败
 *      （改前 = status=ACCEPTED 的行数 ⇒ 值只增不减）
 *   ② `task_created` = **真建出任务**的行数（ACCEPTED 且带 task_id）
 *      （改前与 `llm_accepted` 是同一个 COUNT）
 *      ⇒ 两者**不再是同一个数** ⇒ 「二筛采纳 → 建成任务」现在是一段**真漏斗**,
 *        差值 = `task_create_failed`。
 *   ③ `prefilter_rejected` = 只算**从没进过二筛**的行
 *      （改前用 `prefilter_result LIKE '%预筛%'` 判定, 而"预筛通过"也以"预筛"
 *        开头 ⇒ 二筛拒绝的行被重复计进预筛拒绝 ⇒ 预筛通过率是假的）
 *      ⇒ 现在可以放心显示「预筛通过率」。
 *
 * ⚠️ AI 应用工程师《数据形态规约》§1.3 对这两个桶的措辞写于**旧口径**下, 已过时;
 *   以本注释为准（后端 B3 批次口径, 2026-11-19）。
 */
export interface TriggerFunnel {
  /** 全部收件行（分母: 拒收的也必须落箱, 否则这个数是假的） */
  received: number
  /** 预筛放行 */
  prefilter_passed: number
  /** 预筛阶段拒收的行（**从没进过二筛** ⇒ 不是二筛拒绝的行） */
  prefilter_rejected: number
  /** 二筛采纳的行数 = `task_created` + `task_create_failed` */
  llm_accepted: number
  /** 待二筛 */
  llm_pending: number
  /** 二筛判不采纳 */
  llm_rejected: number
  /** 真建出任务的行数（ACCEPTED 且带 task_id） */
  task_created: number
  /**
   * ⭐ B3 新增桶: 二筛采纳但建任务失败（status=FAILED_CREATE）。0 = 没发生过。
   *
   * ⚠️ 标成**可选**: B3 未合并的后端不返回这个键 ⇒ 缺失即**未知**,
   *   前端必须显示「取不到」而不是 0（"没发生过"是另一件事）。
   */
  task_create_failed?: number
  /**
   * ⭐ B3 新增桶: 预筛放行后被跳过、但不是二筛拒绝的行（当前成因: dedup 冲突）。
   *
   * ⚠️ 同上: 缺失即**未知**, 不写 0。
   */
  skipped_other?: number
  /** status=SKIPPED 合计（预筛拒 + 二筛拒 + 其它跳过） */
  skipped: number
}

/** 投机任务列表的一行 */
export interface SpeculativeTask {
  task_id: string
  title: string
  status: string
  employee_id: string
  conversation_id: string | null
  created_at: string
  is_active: boolean
}

/**
 * ⭐⭐ 投机判据计数 (2026-11-19 批次 UX-v4 · PRD B-01 / AI 规约 §3.1)。
 *
 * ⚠️ `judge_hit_rate` 的 `null` 是后端给的「**判据一次都没被调用过**」
 *   ⇒ 语义是**未知**, 不是 0%。渲染成 0% 就是谎报。
 *
 * ⭐⭐ 切片 1.8-c：投机执行**随旧编排退役** ⇒ 后端在退役态下把三个计数
 *   全部给 `null`（**不是 0**）。语义是「机制不存在」，与「读不出来」
 *   （degraded）和「跑过但一条没建出来」（0）是三件事。
 */
export interface SpeculativeCounters {
  /** 任务表里 source='speculative' 的总条数 (不受列表 20 条上限影响)。0 = 真的一条都没建出来；`null` = 未知/已退役 */
  created_total: number | null
  /** 判据命中次数 (记在建任务之前)。0 = 从没命中过；`null` = 未知/已退役 */
  judge_hit: number | null
  /** 判据未命中次数。0 = 从没未命中过；`null` = 未知/已退役 */
  judge_miss: number | null
  /** 命中率 0..1；`null` = 判据一次都没被调用过 ⇒ **未知, 不是 0%** */
  judge_hit_rate: number | null
}

/**
 * ⭐⭐ 投机结果的交付链状态 (当前恒未实现)。
 *
 * ⚠️ `referenced_count` 恒为 `null` ⇒ 语义是「**未知**」(交付链未实现),
 *   **不是 0 次**。面板显示 0 就是谎报 (AI 规约 §5.2)。
 */
export interface SpeculativeDelivery {
  /** false = 交付链未实现 */
  implemented: boolean
  /** `null` = **未知**(交付链未实现), 不是 0 */
  referenced_count: number | null
  /** 后端写死的说明文案 —— 直接展示, 前端不要另写 */
  note: string
}

/**
 * ⭐⭐ 巡检状态 —— 四个 super-agent 开关的**共同前置**。
 *
 * ⚠️ 降级口径: `degraded=true` 时上面的布尔字段一律是 `null`(未知),
 *   **不写 false** —— 否则面板会把「读不出来」显示成「巡检没在跑」。
 */
export interface PatrolStatus {
  /** 配置层: 该跑吗 (TASK_SCHEDULER_ENABLED)。`null` = 取不到 */
  scheduler_enabled: boolean | null
  /** 进程层: 本进程巡检协程活着吗。`null` = 取不到 */
  loop_alive: boolean | null
  /** 两者皆真才为 true。`null` = 取不到 */
  running: boolean | null
  /** 上次落过心跳的时刻 (ISO8601 UTC)；`null` = 从没落过心跳(开关全关期间不落盘) */
  last_patrol_at: string | null
  /** 上次巡检有没有产出；`null` = 从没落过心跳(未知)；`false` = 落过但空转 */
  last_patrol_produced: boolean | null
  /** 那一轮的计数明细 (空对象 = 没有心跳或心跳里没细节) */
  last_patrol_detail: Record<string, unknown>
  /** 当前开着的 super_agent.* 开关键名；`[]` = 四个全关 */
  switches_on: string[]
  /** 机制为什么不会生效 (空数组 = 前置满足) */
  blockers: string[]
  /** 该源读不出来 */
  degraded: boolean
}

/**
 * ⭐⭐ 投机只读预跑的**可用性事实**（2026-11-19 批次 B3 新增, 整段可选消费）。
 *
 * ⚠️ 为什么必须有它: 投机闸门只放行 risk=READ 的动作, 而 risk 是 **server 级**
 *   的 ⇒ 员工名下没有一个 READ 档 server 时, 投机任务拿到的**每个**工具都会被
 *   DENY ⇒ "投机在跑"其实是个空壳。
 *   ⇒ 面板必须能说清「它在跑, 但跑不出东西」, 不能显示成「投机一切正常」。
 *
 * ⚠️ 三态纪律（这一段全是「不知道就别装知道」的地雷）:
 *   · `usable = false` = 确定**不可用**（该员工名下没有 READ 档 server）
 *   · `usable = null`  = **未知**（读不到扩展源表）, **不是** false
 *   · `allowed_tools = []` = 确定没有可用只读工具; `null` = 未知（未做工具发现）
 */
export interface SpeculativeReadPolicy {
  /** 投机判据可能落到哪些员工（判据覆盖的意图 → 受理员工的并集） */
  employee_ids: string[]
  /** 这些员工**全部**有 READ 档工具才为 true；`null` = 未知（读不到），不是 false */
  usable: boolean | null
  /** 可用只读工具名；`[]` = 确定没有；`null` = 未知 */
  allowed_tools: string[] | null
  /** 不可用时的人话原因（后端原文, 前端直接展示, 不另写一句） */
  blocked_reason: string | null
  /** 每个员工名下 server 的风险档分布（事实表） */
  risk_counts: Record<
    string,
    { READ: number; WRITE: number; EXTERNAL: number; DESTRUCTIVE: number }
  >
  /** 每个员工名下 server 的 id + 风险档 */
  servers: { employee_id: string; id: string; risk: string }[]
  /** 该源读不出来 */
  degraded: boolean
}

export interface AutonomySnapshot {
  watchdog: { events: WatchdogEvent[]; degraded: boolean }
  /**
   * ⭐⭐ 切片 3（规约决策 39）：Trigger 两级过滤**已退役** ⇒
   *   事件入口只留一条（webhook 验签 + 去重 → 建任务），收件箱与 LLM 二筛删除。
   *
   * ⚠️ `retired=true` 的语义是「**机制不存在**」，与 `degraded=true`
   *   （读不出来）和漏斗全 0（跑过但一条没进）是**三件事** ——
   *   渲染成 0 或「取不到」都是谎报。
   */
  trigger: {
    funnel: TriggerFunnel
    degraded: boolean
    /** 机制已退役（切片 3） */
    retired?: boolean
    /** 退役原因（后端给，前端原样渲染） */
    reason?: string
  }
  speculative: {
    tasks: SpeculativeTask[]
    counters: SpeculativeCounters
    delivery: SpeculativeDelivery
    /**
     * ⭐ 切片 1.8-c：`true` = 投机执行**机制已退役**（随旧编排删除）。
     *
     * ⚠️ 与 `degraded=true`（读不出来）是**两件事**：退役时后端读得很清楚，
     *   只是这个机制不存在了 ⇒ 面板要说「已退役」，不能说「取不到」，
     *   更不能显示 0（那是谎报：它压根没跑过）。
     */
    retired?: boolean
    /** 退役原因（后端原话，直接展示，前端不另写） */
    reason?: string
    /**
     * ⭐ B3 新增（整段可选）: 投机只读预跑可用性。
     *
     * ⚠️ 标成**可选**: B3 未合并的后端不返回这一段 ⇒ 缺失即**未知**
     *   （面板显示「取不到」, 不是「不可用」, 更不是「正常」）。
     */
    read_policy?: SpeculativeReadPolicy
    degraded: boolean
  }
  switches: { values?: Record<string, boolean>; degraded: boolean }
  patrol: PatrolStatus
}

export function getAutonomySnapshot(): Promise<AutonomySnapshot> {
  return request<AutonomySnapshot>('/observability/autonomy')
}

/** 运行时开关（管理页「自主运行开关」区数据源） */
export interface SwitchItem {
  key: string
  value: boolean
  description: string
}

export function getSettings(): Promise<{ switches: SwitchItem[]; cache_ttl_seconds: number }> {
  return request<{ switches: SwitchItem[]; cache_ttl_seconds: number }>('/settings')
}

export function putSetting(key: string, value: boolean): Promise<{ key: string; value: boolean }> {
  return request<{ key: string; value: boolean }>(`/settings/${key}`, {
    method: 'PUT',
    body: JSON.stringify({ value }),
  })
}
