/**
 * ============================================================
 * stores/workforce.ts — 数字员工名册 / 任务台 / 审批中心
 * ============================================================
 *
 * ⭐ 为什么把这三块放一个 store 而不是三个:
 *   它们共享**同一份**"当前任务上下文"—— 审批中心批的就是任务台里那一行,
 *   名册里的员工是任务台的派单下拉项。拆成三个 store 会让"刷新任务后
 *   审批列表要不要跟着刷"变成跨 store 的同步问题, 而这恰恰是最容易漏的一步:
 *   批完之后任务状态从 WAITING_APPROVAL 变 EXECUTING, 若不同步,
 *   审批中心会**继续显示**一条已批过的待办, 用户会以为没生效而重复批。
 *   单 store 里 decide() 内部先刷审批再刷任务, 顺序被写死在同一处。
 *
 * ⭐ 状态徽标的中文名本地维护而**不**由后端下发:
 *   状态机的取值是内核契约(app.tasks.state_machine), 但"徽标长什么样"
 *   是展示层的事。放进后端会让每次改文案都要发版; 放进前端则与既有
 *   ThinkingProcess.tsx 的做法一致(前端只做兜底映射)。
 */

import { create } from 'zustand'
import { isForbiddenError, isMigrationError, type MigrationInfo } from '../api/client'
import {
  listEmployees,
  listTasks,
  listApprovals,
  decideApproval,
  createTask,
  runTask,
  getTaskActions,
  getTaskEvents,
  type TaskItem,
  type TaskActionItem,
  type TaskEventItem,
  type ApprovalItem,
  type EmployeeItem,
  type TaskStatus,
  type RunTaskResult,
} from '../api/tasks'

/** 状态徽标文案。key 与后端 TaskStatus 逐字一致。 */
export const STATUS_LABELS: Record<TaskStatus, string> = {
  PENDING: '待规划',
  PLANNING: '规划中',
  PLANNED: '已规划',
  EXECUTING: '执行中',
  WAITING_APPROVAL: '等审批',
  VERIFYING: '验收中',
  DONE: '已完成',
  FAILED: '已失败',
  CANCELLED: '已取消',
}

/** 终态: 不可再迁出。任务台据此决定是否显示"推进"操作。 */
export const TERMINAL_STATUSES: TaskStatus[] = ['DONE', 'FAILED', 'CANCELLED']

/**
 * ⭐⭐ 名册请求的**在飞去重**槽 (2026-10-29 浏览器级回归实测)。
 *
 * 为什么它是模块级而不是 state 里的字段:
 *   它不是"业务状态"(没有 UI 读它), 是**并发控制**。
 *   放进 state 会在每次 set 时触发订阅者更新, 而它对外没有意义。
 *
 * ⭐ 为什么需要它:
 *   名册有多个挂载点会在同一帧调 loadRoster (ModuleRail / EmployeesRoster /
 *   ChiefHome / EmployeeWorkspace / WorkforceView), 它们的守卫都是
 *   `employees.length === 0` —— 取到之前所有守卫同时为真 ⇒ 首屏并发打出
 *   N 个一模一样的 GET /api/employees。实测首屏 2 次、相隔 3ms。
 *   ⇒ 同一时刻只允许一次名册请求在飞。
 *
 * ⚠️ 只合并**并发**, 不合并顺序请求: ModuleRail 的 30s 轮询是为了**刷新**
 *   状态灯, 必须真的再发一次。
 */
let rosterInFlight: Promise<void> | null = null
/**
 * ⭐⭐ 审批待办的**在飞请求**去重 (2026-10-30 批次 8-P)。
 *
 * 背景: 「待我审批」这份数据有**两个**并发调用点 ——
 *   MessageDock.toggle() (点通知 FAB 时) 与 NotificationDrawer 挂载时,
 *   两者在**同一帧**里各调一次 loadApprovals()
 *   ⇒ 实测开一次通知抽屉打**两次** GET /api/approvals。
 *   ⇒ 名册早就踩过同一个坑(五个挂载点并发打名册端点), 修法是
 *     「在飞请求去重」—— 锁放在**这个 store**里, 只此一处。
 *
 * ⚠️ 为什么**按 status 分键**而不是一把全局锁:
 *   loadApprovals(status) 的 status 是**集合的口径** —— pending 与 approved
 *   是两个不同的集合, 合并它们等于把一个集合的结果写进另一个的口袋。
 *   ⇒ 锁必须按 status 分开。
 *
 * ⚠️ 为什么是"在飞去重"而不是"有数据就跳过":
 *   审批中心在审批完一条后要**刷新**(待办数要减 1),
 *   "有数据就不请求"会让界面永远停在第一帧 ⇒ 那是错的。
 *   ⇒ 只合并**并发**请求, 顺序请求照发。
 *
 * ⭐⭐⭐ 但**写操作之后的刷新必须能强行发新请求** (2026-11-01 批次 8-X)。
 *
 *   为什么这是真的洞: 去重合并的是「**写之前**就发起」的那次请求,
 *   它的响应里带的是**旧数据**(审批单还没定案)。
 *   ⇒ 写之后的刷新若复用它 ⇒ 待办**永远消不掉** ⇒ 用户以为没批成功而重复批。
 *   ⇒ 症状与"审批中心没刷新"**一模一样**, 但病因在别处 ⇒ 必须分开修。
 *   ⇒ 修法两条, 缺一不可:
 *     ① `force: true` ⇒ 跳过去重, 写后刷新**必须**发新请求;
 *     ② 请求序号 ⇒ 旧响应晚到时**丢弃**, 不许盖掉新数据。
 *   ⇒ 只做①: 新请求发出去了, 但旧响应随后到达 ⇒ 又把旧数据写回去;
 *     只做②: 旧响应被丢了, 但根本没有新请求 ⇒ 界面停在旧数据。
 */
const approvalsInFlight = new Map<string, Promise<void>>()
/**
 * ⭐⭐⭐ 审批请求的**序号** (2026-11-01 批次 8-X)。
 *
 * 按 status 分键(与去重锁同一口径): 同一个 status 下, **后发起的**才算数。
 * ⇒ 过期响应到达时直接丢弃 —— 它带的是**旧**数据, 写回去等于把
 *   「已经定案的审批单」又摆回待办列表。
 */
const approvalsRequestSeq = new Map<string, number>()
/**
 * ⭐ 工作态徽标文案(虚拟办公室)。与 STATUS_LABELS 是**两回事**:
 *   STATUS_LABELS 说的是**任务**到哪一步了(9 态);
 *   这里说的是**员工此刻在干什么**(4 态 + unknown)。
 *   同一个 PENDING 任务, 在任务台是"待规划", 在办公室是"排队待跑"。
 *
 * ⚠️ unknown 必须在表里: "算出来是空闲"与"算不出来"在界面上必须可区分。
 *   后端把统计查询失败显式标成 unknown(见 app/api/tasks.py::_office_stats),
 *   前端不能把它悄悄落回"空闲"—— 那正是"降级把故障伪装成正常"。
 */
export const WORK_STATE_LABELS: Record<string, string> = {
  running: '执行中',
  awaiting_approval: '等审批',
  queued: '排队待跑',
  idle: '空闲',
  unknown: '状态未知',
}

/**
 * ⭐ 运行器**真正能推进**的状态。
 *
 * 真相在后端 app/tasks/runner.py::execute_task: 只有 PENDING(完整推进)
 * 与 EXECUTING(重入) 会真的进图; 其余状态一律返回 skipped。
 * 前端只在这两种状态上显示运行入口 —— 否则用户会点到一个注定返回
 * "状态不在可执行集"的按钮, 而那在用户看来就是"点了没反应"。
 *
 * ⚠️ 这不是安全边界: 后端状态机才是。放在前端只是**别给人一个死按钮**。
 */
export const RUNNABLE_STATUSES: TaskStatus[] = ['PENDING', 'EXECUTING']

/**
 * 风险档位徽标文案。缺省档在闸门里是 DESTRUCTIVE, 这里也照样标"不可逆"。
 * ⚠️ 颜色字段已删: 语义色唯一出处是 theme/semantic.ts 的 RISK_TONES ——
 *   store 只管文案, 不再兼任第二份色表 (antd 预设那套曾与 CSS var 那套并存)。
 */
export const RISK_LABELS: Record<string, { text: string }> = {
  READ: { text: '只读' },
  WRITE: { text: '可逆写' },
  EXTERNAL: { text: '外部副作用' },
  DESTRUCTIVE: { text: '不可逆' },
}

/**
 * ⭐ 动作结局徽标文案 (2026-10-30 批次 8-N)。
 *
 * ⚠ 与 STATUS_LABELS 是**两回事**: 那个说的是**任务**到哪一步了(9 态),
 *   这个说的是**动作**(一次工具调用)本身的结果。两个域的取值会撞名
 *   (FAILED 两边都有)但含义不同 —— 合并成一张表就会让两个域互相顶替。
 *
 * ⚠ 键必须覆盖后端 app/actions/bus.py 里定义的**全部**动作状态:
 *   EXECUTED / FAILED / REJECTED / PENDING_APPROVAL / EXECUTING /
 *   REPLAYED / DENIED。少一个, 那个状态就会以英文原样漏到界面上 ——
 *   而同一张表里的"风险"列已经是中文 ⇒ 同表两个口径。
 *
 * ⚠ 颜色不在这里: 语义色唯一出处是 theme/semantic.ts 的 ACTION_TONES。
 *   本表只管文案(与 STATUS_LABELS / RISK_LABELS 同款分工)。
 */
export const ACTION_LABELS: Record<string, string> = {
  EXECUTED: '已执行',
  FAILED: '执行失败',
  REJECTED: '已拒绝',
  PENDING_APPROVAL: '待审批',
  EXECUTING: '执行中',
  REPLAYED: '已重放',
  DENIED: '已被拦截',
}

/**
 * ⭐ 任务来源文案 (2026-10-30 批次 8-N)。
 *
 * 后端 tasks.source 的取值是 manual | event | schedule(API 契约),
 * 另有一个 demo —— 演示夹具的**诚实标注**(backend/scripts/dev/seed_demo_tasks.py
 * 的 DEMO_SOURCE)。漏掉 demo 的后果很具体: 演示任务的"来源"列会摆一个
 * 裸 "demo", 读者根本不知道那是什么。
 *
 * ⚠ 键与后端**两个独立来源**逐字对齐:
 *   · backend/app/api/tasks.py 的 CreateTaskRequest.source 描述(API 契约)
 *   · backend/scripts/dev/seed_demo_tasks.py 的 DEMO_SOURCE(演示夹具)
 *   跨源核对由 backend/tests/tasks/test_display_names.py 守着 ——
 *   后端加了新取值而这里没加, 那条守卫会红。
 */
export const SOURCE_LABELS: Record<string, string> = {
  manual: '人工创建',
  event: '事件触发',
  schedule: '定时调度',
  demo: '演示数据',
}

/**
 * ⭐ 审批单状态文案 (2026-10-30 批次 8-O)。
 *
 * 通知抽屉里那一条审批详情原来直接渲染 `{a.status}` ⇒ 界面上摆的是
 * 英文原文 pending / approved / rejected / expired —— 与同一屏的
 * 「待我审批」中文标题两个口径(8-N 同族缺陷)。
 *
 * ⚠️ 键必须覆盖后端 `app/tasks/repo.py::APPROVAL_STATUSES` 的**全部**取值。
 * 少一个, 那个状态就会以英文原样漏到界面上。
 * 跨源核对由 backend/tests/test_permission_capability_visibility.py 守着 ——
 * 后端加了新取值而这里没加, 那条守卫会红。
 */
export const APPROVAL_LABELS: Record<string, string> = {
  pending: '待审批',
  approved: '已批准',
  rejected: '已拒绝',
  expired: '已过期',
}

interface WorkforceState {
  employees: EmployeeItem[]
  tasks: TaskItem[]
  /**
   * ⭐ 任务的**总条数** (2026-10-30 批次 8-L)。
   *
   * 为什么不能拿 `tasks.length` 顶着: 列表接口有 limit(默认 50),
   * `.length` 只是"这一页有几条" ⇒ 数据量超过 limit 时徽标永久封顶。
   * 后端按**与列表相同的过滤条件**算好 total 下发, 前端只负责显示。
   *
   * ⚠️ 与 `tasks` 必须是**同一次响应**带来的两个数 —— 不同源就会打架。
   */
  tasksTotal: number
  /**
   * ⭐ 非终态任务条数 (2026-10-30 批次 8-L)。
   *
   * 同 tasksTotal: 与 tasks / tasksTotal **同一次响应**、**同一 scope**。
   * 员工工作台那句「共 N 个任务，其中 M 个进行中」把两个数并排 ——
   * N 与 M 必须同源, 否则读者互相验算时会对不上。
   */
  tasksActiveTotal: number
  approvals: ApprovalItem[]
  /**
   * ⭐ 待审批的**总条数** (2026-10-30 批次 8-L)。同 tasksTotal 的理由。
   */
  approvalsTotal: number
  /**
   * ⭐ `approvals` / `approvalsTotal` 这组数**对应的口径** (2026-10-30 批次 8-P)。
   *
   * ⭐⭐ 为什么必须显式记下来: `approvalsTotal` 是「status 这个集合的总数」。
   *   界面把它标成「待批 N」—— 一旦有人 `loadApprovals('approved')`,
   *   这个数就**不再**是待批数, 而界面上还写着「待批」
   *   ⇒ 显示的是**另一个集合**的数(与 `tasksScope` 同一族纪律, 见 8-L)。
   * ⇒ 消费方据此判断该不该显示这个数; 口径对不上就**不显示**,
   *   而不是显示一个来源不明/来源不同的数。
   */
  approvalsScope: { status: string } | null
  /**
   * ⭐ `tasks` / `tasksTotal` 这组数**对应的过滤条件** (2026-10-30 批次 8-L)。
   *
   * ⭐⭐ 为什么必须显式记下来:
   *   `tasks` 是**共享槽位**, 而两个消费方要的集合**不同** ——
   *     · 任务台 (WorkforceView)   要**全部**任务        → loadTasks()
   *     · 员工工作台 (EmployeeWorkspace) 要**某个员工**的任务 → loadTasks({employee_id})
   *   两者写同一个槽位 ⇒ 后写的覆盖先写的。
   *   ⇒ 若 total 不带 scope, 界面就会显示**另一个集合**的总数
   *     (工作台写「共 3 个任务」而该员工其实有 137 个)。
   *
   *   ⇒ 组件读 total 前**必须校验 scope 匹配**, 不匹配就不显示那个数
   *     (显示"—" = 还没取到, 而不是显示一个属于别的集合的数)。
   */
  tasksScope: { status?: string; employee_id?: string } | null
  /** 选中的任务 id; 任务台右侧详情面板据此加载动作账本 */
  selectedTaskId: string | null
  selectedActions: TaskActionItem[]
  /** 选中任务的状态流转事件(append-only) —— 转交/审批/验收的审计时间线 */
  selectedEvents: TaskEventItem[]

  loadingRoster: boolean
  loadingTasks: boolean
  loadingApprovals: boolean
  deciding: number | null
  /** 正在被运行的任务 id(用于给该行的按钮转圈) */
  runningTaskId: string | null
  /**
   * ⭐⭐⭐ 错误**分域** (2026-10-31 批次 8-T):
   *   以前这里只有一个 `error`, 6 个操作都往里写, 而**没有任何组件读它**
   *   ⇒ 请求挂了没人知道 ⇒ 界面把它渲染成「没有」(名册页显示
   *   「名册还没有员工」, 任务页显示「还没有交办过任务」+ 派单引导)。
   *
   *   而且共用一个字段会让错误**串台**: 名册失败会把任务台也染成「取不到」,
   *   反之亦然 ⇒ 用户看到的失败原因可能属于另一个域。
   *
   *   ⇒ 每个域一个字段。审批另有 `approvalsForbidden`/`approvalsLoadError`
   *   (2026-10-29 批次 8-F 加的, 那是本条纪律的**先例**)。
   */
  /** 名册取不到的原因 (loadRoster) */
  rosterError: string | null
  /** 任务列表取不到的原因 (loadTasks) */
  tasksError: string | null
  /**
   * ⭐ **迁移态**（切片 1 停用闸门，决策 71）。
   *
   * 名册 / 任务台 / 审批中心在切片 1 一律 503 + 迁移标记 ⇒ 这不是「故障」，
   * 也不是「没有待办」⇒ 必须显式摆出「正在升级」，让界面说真话。
   *
   * ⚠️ 与各域的错误字段**分开**：迁移态不是错误（不该弹红色错误框），
   *   真故障也不是迁移（真故障必须照旧报错）⇒ 两者不能共用一个槽位。
   */
  migration: MigrationInfo | null
  /**
   * ⭐⭐⭐ 动作**执行**类操作 (跑任务/批审批) 的失败留痕 —— 这些会 throw, 调用方自己接。
   *
   * ⚠️ **它不再兼任"动作明细取不到"** (2026-11-01 批次 8-X 拆开):
   *   以前「取明细失败」与「跑任务失败」写**同一个**槽位, 而账本面板把它
   *   当成"明细取不到" ⇒ 上一个任务的失败会顶着**下一个任务**的面板显示
   *   (「取不到这份数据」+ 别人的错误原文), 而下一个任务其实取得好好的。
   *   ⇒ 两类失败各有各的落点: 执行类在这儿, 明细类在 `detailError`。
   */
  actionError: string | null
  /**
   * ⭐⭐⭐ 动作**明细**取不到的原因 (selectTask)。
   *
   * 为什么单独一个字段 (2026-11-01 批次 8-X):
   *   账本面板要回答的是「**这个任务**的动作明细取到了吗」, 而
   *   `actionError` 装的是「最近一次动作操作失败了」—— 两者不是一回事。
   *   共用一个槽位 ⇒ ① 明细失败会显示成"取不到"但其实是"执行失败";
   *   ② 别人的失败会串到当前面板上。
   *   ⇒ 归属由**写它的那个动作**保证: 只有 selectTask 写它, 且
   *     写之前会校验落点(见 selectTask 实现), 成功时清空。
   */
  detailError: string | null
  /**
   * ⭐⭐ 动作明细**正在取** (selectTask 在飞)。
   *
   * 为什么要有它 (2026-11-01 批次 8-X):
   *   取明细的整个窗口里 `selectedActions` 是空的 ⇒ 账本面板会算出
   *   phase='empty' ⇒ 渲染「这个任务还没有执行任何动作。」——
   *   而真相是"**还在取**"。那是界面在还没到的时候断言了一件假的事。
   */
  loadingTaskDetail: boolean
  /**
   * ⭐⭐ 审批待办**取不到**的原因 (2026-10-29 批次 8-F 加)。
   *
   * 为什么要有这两个标志位:
   *   审批中心以前只有一个 `approvals: ApprovalItem[]`。取不到时它停在
   *   初值 [] ⇒ antd Table 渲染成空态「当前没有待审批的动作」⇒
   *   **403(我没权限看) 与 500(服务端挂了) 都被演成「没有待办」**。
   *   用户会把"我看不到"误读成"没有需要我批的东西", 于是审批被静默跳过。
   *   ⭐ 这与虚拟办公室那条「unknown 必须存在」是同一族病:
   *   **"算不出来" 与 "算出来是没有" 必须在界面上可区分**。
   *
   *   - approvalsForbidden: true ⇒ 403 ⇒ 显示「你没有审批权限」
   *   - approvalsLoadError: 非空 ⇒ 其它错误(500/网络) ⇒ 显示「加载失败」
   *   - 两者都为空 ⇒ 真的没有待办 ⇒ 才显示空态文案
   */
  approvalsForbidden: boolean
  approvalsLoadError: string | null

  loadRoster: () => Promise<void>
  loadTasks: (filter?: { status?: string; employee_id?: string }) => Promise<void>
  /**
   * ⭐⭐⭐ `force: true` = **跳过去重**, 强制发新请求 (2026-11-01 批次 8-X)。
   *
   * 为什么需要它: 写操作(批准/运行)之后的刷新, 若复用「写之前」那次在飞请求,
   * 拿到的就是**旧数据** ⇒ 已经定案的审批单被写回待办 ⇒ 待办永远消不掉。
   */
  loadApprovals: (status?: string, opts?: { force?: boolean }) => Promise<void>
  selectTask: (taskId: string | null) => Promise<void>
  /**
   * ⭐ 建完任务后**重载哪个集合**由调用方声明 (2026-10-31 批次 8-R)。
   *
   * 为什么必须让调用方声明:
   *   store.tasks / store.tasksScope 是**共享槽位** —— 任务台(全量)与
   *   工作台(按 employee_id)写同一格。建任务的刷新如果用**无 filter** 的
   *   loadTasks(), 就会把工作台的「按员工」口径冲掉 ⇒ 徽标从「共 N 个任务」
   *   退化成「—」, 提示文案谎称「正在取这个员工的任务…」(其实请求已结束)。
   *   ⇒ 那个「—」本来是 8-L「计数必须同源」的正确退化, 被这次刷新打掉了。
   *   ⇒ 重载的 filter 必须由**调用方**按"我要看的那个集合"声明。
   *
   * ⚠️ 调用方不传 filter ⇒ 重载全量 (任务台的行为, 保持不变)。
   */
  createTask: (
    data: Parameters<typeof createTask>[0],
    filter?: { status?: string; employee_id?: string },
  ) => Promise<void>
  runTask: (taskId: string) => Promise<RunTaskResult>
  decide: (approvalId: number, approve: boolean, note?: string) => Promise<ApprovalItem>
}

/**
 * ⭐ 「待批 N」这个数**能不能显示** (2026-10-30 批次 8-P)。
 *
 * ⭐⭐ 为什么要有这个纯函数: `approvalsTotal` 是「status 这个集合的总数」,
 *   而界面把它标成「待批 N」—— 一旦有人 `loadApprovals('approved')`,
 *   这个数就**不再**是待批数, 而界面上还写着「待批」
 *   ⇒ 显示的是**另一个集合**的数(8-L 的同族病)。
 *
 * ⇒ 口径必须**明确是 pending** 才显示; 口径未知(还没取过)也**不显示** ——
 *   「算不出来」与「算出来是 0」在界面上必须可区分
 *   (与「unknown 必须存在」同一族)。
 *
 * ⚠️ 规则放在**这里**(拥有这组数的 store), 不抄到每个消费点 ——
 *   抄 N 份就会漏掉第 N+1 个(与名册"在飞去重"的锁同一条纪律)。
 *
 * ⭐⭐⭐ 批次 8-AA 补: **「取不到」也是「算不出来」**, 不是「算出来是 0」。
 *
 *   缺陷 (探针取证, 不是推演):
 *     loadApprovals 失败时, store 把 approvalsTotal **清零**, 却**仍然记着**
 *     approvalsScope ⇒ 本函数**只判口径** ⇒ 返回 **0**
 *     ⇒ 「审批端点挂了」被渲染成「没有待批」——
 *     而通知 FAB 是**常驻**表面 ⇒ 徽标整枚消失 ⇒ 与「真的 0」不可区分
 *     ⇒ 审批被**静默跳过**。
 *
 *   ⇒ 现在失败(403 / 500)与「没取过」一样返回 null,
 *     由 pendingApprovalUnavailable 把「取不到」**单独说出来**(见下)。
 */
export function pendingApprovalCount(state: {
  approvalsTotal: number
  approvalsScope: { status: string } | null
  approvalsForbidden: boolean
  approvalsLoadError: string | null
}): number | null {
  if (pendingApprovalUnavailable(state)) return null
  if (!state.approvalsScope || state.approvalsScope.status !== 'pending') return null
  return state.approvalsTotal
}

/**
 * ⭐⭐ 「待批 N」是不是**取不到** (批次 8-AA)。
 *
 * ⭐⭐⭐ 为什么必须与 pendingApprovalCount **分成两个出口**:
 *   两种状态都让「这个数显示不出来」, 但**含义完全相反** ——
 *     · 「没取过」   ⇒ 无话可说 (还没试过, 不该挂任何标记)
 *     · 「取不到」   ⇒ **必须说出来** (用户需要知道审批被漏掉了)
 *   ⇒ 一个 number|null 分不开它们 ⇒ 消费点只能把两者当成同一件事:
 *     要么拿「没取过」当「取不到」(挂一个无意义的标记),
 *     要么拿「取不到」当「没取过」(= 本批修掉的缺陷: 徽标消失, 与 0 不可区分)。
 *
 * ⚠️ 只读 store **自己**的失败标志(403 / 其它错误), 不重新发请求 ——
 *   规则只写一处(拥有这组数的 store)。
 */
export function pendingApprovalUnavailable(state: {
  approvalsForbidden: boolean
  approvalsLoadError: string | null
}): boolean {
  return state.approvalsForbidden || !!state.approvalsLoadError
}

/**
 * ⭐ 这批 tasks / tasksError 是不是「**全量集合**」(任务台 / 编排页的口径)?
 *
 * 为什么要有这个判据 (批次 8-T):
 *   `tasks` 是**共享槽位** —— 工作台按 `employee_id` 加载, 任务台/编排页按
 *   全量加载, 两者写同一格。⇒ `tasksError` 也会串台:
 *   工作台挂掉时, 任务台会显示「取不到」, 而它自己的列表其实好着。
 *   ⇒ 消费方必须核对作用域, 只认**自己发起的那次**失败。
 *
 * ⚠️ `scope` 为 null 时**不算**全量: null = 从没加载过, 而不是"加载了全量"。
 */
export function isAllTasksScope(scope: { status?: string; employee_id?: string } | null): boolean {
  return !!scope && scope.status === undefined && scope.employee_id === undefined
}

export const useWorkforceStore = create<WorkforceState>((set, get) => ({
  employees: [],
  tasks: [],
  tasksTotal: 0,
  tasksActiveTotal: 0,
  tasksScope: null,
  approvals: [],
  approvalsTotal: 0,
  approvalsScope: null,
  selectedTaskId: null,
  selectedActions: [],
  selectedEvents: [],
  loadingRoster: false,
  loadingTasks: false,
  loadingApprovals: false,
  deciding: null,
  runningTaskId: null,
  rosterError: null,
  tasksError: null,
  actionError: null,
  detailError: null,
  /**
   * ⭐ **迁移态**（切片 1 停用闸门，决策 71）。
   *
   * 名册 / 任务台 / 审批中心在切片 1 一律 503 + 迁移标记 ⇒ 这不是「故障」，
   * 也不是「没有待办」⇒ 必须显式摆出「正在升级」，让界面说真话。
   *
   * ⚠️ 与各域的错误字段**分开**：迁移态不是错误（不该弹红色错误框），
   *   真故障也不是迁移（真故障必须照旧报错）⇒ 两者不能共用一个槽位。
   */
  migration: null,
  loadingTaskDetail: false,
  approvalsForbidden: false,
  approvalsLoadError: null,

  loadRoster: async () => {
    // ⭐⭐ 并发去重 (2026-10-29 浏览器级回归实测):
    //   名册有**五个**挂载点会在同一帧里调 loadRoster:
    //   ModuleRail(左栏, 全局常驻) / EmployeesRoster(员工名册画布) /
    //   ChiefHome(主管首页) / EmployeeWorkspace(工作台) / WorkforceView(任务台)。
    //   它们的守卫都是 `employees.length === 0` —— 而"取到之前"这个窗口里
    //   **所有**守卫同时为真 ⇒ 首屏并发打出 N 个**一模一样的** GET /api/employees。
    //   实测 (Playwright 真浏览器): 首屏 2 次, 相隔 3ms。
    //
    //   ⭐ 为什么不在每个组件里加锁: 那是把同一个不变量抄 N 份,
    //   下次加第五个调用点就漏了。而"同一时刻只该有一次名册请求"
    //   是**这个 store 的**不变量 ⇒ 锁放在 store 里, 只有一处。
    //
    //   ⭐ 为什么是"在飞请求去重"而不是"已加载就跳过":
    //   ModuleRail 每 30s 轮询一次, 目的是**刷新**状态(谁在忙)。
    //   "有数据就不请求"会让状态永远停在首屏那一帧 ⇒ 那是错的。
    //   所以只合并**并发**请求, 顺序请求照发。
    if (rosterInFlight) return rosterInFlight
    set({ loadingRoster: true, rosterError: null })
    rosterInFlight = (async () => {
      try {
        const res = await listEmployees()
        set({ employees: res.employees, loadingRoster: false, rosterError: null, migration: null })
      } catch (e: any) {
        // ⭐ 失败**不清** employees: 上一次的名册可能还是对的,
        //   但界面必须把「这次没取到」说出来 (批次 8-T)。
        // ⭐ 迁移态(切片 1 停用)不是故障 ⇒ 单独一个槽位, 不占用 rosterError。
        if (isMigrationError(e)) {
          set({ loadingRoster: false, migration: e.info })
          return
        }
        set({ loadingRoster: false, rosterError: e?.message ?? '名册加载失败' })
      }
    })()
    try {
      await rosterInFlight
    } finally {
      // ⚠️ 必须在 await **之后**清: 否则并发进来的第二个调用会拿到
      //   一个"还没开始请求"的旧 promise, 静默地什么都不做。
      rosterInFlight = null
    }
  },

  loadTasks: async (filter) => {
    set({ loadingTasks: true, tasksError: null })
    try {
      // ⭐ 一次响应同时给"这一页"与"总数" —— 两者必须同源, 不同源会打架。
      const res = await listTasks(filter)
      set({
        tasks: res.tasks,
        tasksTotal: res.total,
        tasksActiveTotal: res.active_total,
        // ⭐ scope 与数据**同一次请求**产生 —— 记下这批数是"谁的集合"。
        tasksScope: { status: filter?.status, employee_id: filter?.employee_id },
        loadingTasks: false,
        tasksError: null,
        migration: null,
      })
    } catch (e: any) {
      // ⚠️ 失败时 tasks 保持原样(可能是上一次的), 但 tasksError 必须摆出来 ——
      //   否则界面只剩一个空列表, 用户会读成"这个员工没有任务"(批次 8-T)。
      // ⭐⭐ 失败时**也要记 scope** (与 loadApprovals 同一款判据, 8-F):
      //   tasksScope 说"槽位里这批数是谁的集合"。失败时若不记,
      //   工作台就分不清"这个失败是不是我的" ⇒ 只能显示空态 ⇒ 又在撒谎。
      //   同时把 tasks/total **清掉**: scope 已经换成"我"了, 而槽位里
      //   还是别人的数 ⇒ 那会造成跨作用域串台 (徽标数显示别人的总数)。
      // ⭐ 迁移态(切片 1 停用)不是故障 ⇒ 单独一个槽位, 不占用 tasksError。
      if (isMigrationError(e)) {
        set({
          loadingTasks: false,
          migration: e.info,
          tasksScope: { status: filter?.status, employee_id: filter?.employee_id },
          tasks: [],
          tasksTotal: 0,
          tasksActiveTotal: 0,
        })
        return
      }
      set({
        loadingTasks: false,
        tasksError: e?.message ?? '任务列表加载失败',
        tasksScope: { status: filter?.status, employee_id: filter?.employee_id },
        tasks: [],
        tasksTotal: 0,
        tasksActiveTotal: 0,
      })
    }
  },

  loadApprovals: async (status = 'pending', opts?: { force?: boolean }) => {
    // ⭐⭐ 在飞请求去重 (2026-10-30 批次 8-P): 通知 FAB 与通知抽屉在同一帧
    //   各调一次 ⇒ 实测开一次抽屉打两次 GET /api/approvals。
    //   锁按 status 分键(pending 与 approved 是两个集合) ⇒ 见模块头的说明。
    // ⭐⭐⭐ 8-X: 写操作之后的刷新必须**跳过去重**(`force: true`) ——
    //   否则它会复用「写之前」那次请求, 而那次响应里带的是**旧数据**
    //   ⇒ 已经定案的审批单被写回待办 ⇒ 待办永远消不掉(见模块头)。
    const force = opts?.force === true
    const inflight = approvalsInFlight.get(status)
    if (inflight && !force) return inflight

    // ⭐⭐⭐ 请求序号: 同一个 status 下**后发起的**才算数(见模块头)。
    const seq = (approvalsRequestSeq.get(status) ?? 0) + 1
    approvalsRequestSeq.set(status, seq)
    /** 这次响应是不是已经过期了(有更新的请求发出去了)。 */
    const stale = () => approvalsRequestSeq.get(status) !== seq

    // ⭐ 审批有**自己的**失败状态 (approvalsForbidden / approvalsLoadError),
    //   不碰分域错误字段 —— 那是 8-F 定的口径 (403 与 500 必须分开)。
    set({ loadingApprovals: true })
    const p = (async () => {
      try {
        const res = await listApprovals(status)
        // ⭐⭐⭐ 过期响应**直接丢弃**: 它带的是旧数据, 写回去等于把
        //   「已经定案的审批单」又摆回待办列表(批次 8-X)。
        if (stale()) return
        set({
          approvals: res.approvals,
          approvalsTotal: res.total,
          // ⭐⭐ 口径必须**记下来** (2026-10-30 批次 8-P): approvalsTotal 是
          //   "status 这个集合的总数"。界面把它标成「待批 N」——
          //   一旦有人 loadApprovals('approved'), 这个数就**不再**是待批数,
          //   而界面上还写着「待批」⇒ 显示的是另一个集合的数(8-L 同族病)。
          //   ⇒ 消费方据此判断该不该显示这个数。
          approvalsScope: { status },
          loadingApprovals: false,
          // ⭐ 取到了 ⇒ 之前那两种"取不到"的状态必须清掉, 否则一次 403
          //   之后的成功加载还挂着「无权」横幅 —— 那是在说谎。
          approvalsForbidden: false,
          approvalsLoadError: null,
        })
      } catch (e: any) {
        // ⭐⭐⭐ 过期响应的**失败**同样要丢弃: 它报的是"这次取不到",
        //   而实际上新请求已经取到了 ⇒ 挂一个错横幅就是在说谎(批次 8-X)。
        if (stale()) return
        // ⭐ 403 与其它错误**必须分开**: 前者是"你没权限"(界面如实说),
        //   后者是"取不到"(界面必须报故障)。两者都**不能**退化成空态 ——
        //   空态说的是"确实没有待批的东西", 而那在这里是假的。
        if (isForbiddenError(e)) {
          set({
            loadingApprovals: false,
            approvals: [],
            // ⭐ 失败时 total 必须**一起清零** —— 留着上一次的旧值,
            //   界面会显示一个"上一次取到的总数", 而这次根本没取到。
            approvalsTotal: 0,
            // ⚠️ 失败时**也要**记口径: 否则残留的 scope 会让界面以为
            //   那个数还是"pending 的总数"(它已经清零了, 但口径标签还在)。
            approvalsScope: { status },
            approvalsForbidden: true,
            approvalsLoadError: null,
          })
          return
        }
        // ⭐ 迁移态(切片 1 停用)既不是 403 也不是故障 ⇒ 单独一个槽位。
        //   ⚠️ 不许落到下面的 approvalsLoadError: 那会把「正在升级」
        //   渲染成「取不到审批待办」(故障), 语义完全错了。
        if (isMigrationError(e)) {
          set({
            loadingApprovals: false,
            migration: e.info,
            approvals: [],
            approvalsTotal: 0,
            approvalsScope: { status },
            approvalsForbidden: false,
            approvalsLoadError: null,
          })
          return
        }
        set({
          loadingApprovals: false,
          approvals: [],
          approvalsTotal: 0,
          approvalsScope: { status },
          approvalsForbidden: false,
          approvalsLoadError: e?.message ?? '审批待办加载失败',
        })
      }
    })()
    approvalsInFlight.set(status, p)
    try {
      await p
    } finally {
      // ⚠️ 必须在 await **之后**清: 否则并发进来的第二个调用会拿到
      //   一个"还没开始请求"的旧 promise, 静默地什么都不做。
      // ⭐⭐⭐ 8-X: 但只删**自己**那份 —— force 的新请求可能已经占了这个键,
      //   旧请求的 finally 若无条件删 ⇒ 新请求的锁被误删 ⇒ 去重彻底失效。
      if (approvalsInFlight.get(status) === p) approvalsInFlight.delete(status)
    }
  },

  selectTask: async (taskId) => {
    set({
      selectedTaskId: taskId,
      selectedActions: [],
      selectedEvents: [],
      // ⭐⭐⭐ 8-X: 明细失败与执行失败**分家** (见状态接口上的说明) ——
      //   换任务时把上一个任务的明细错误一起带走, 否则它会顶着新任务的面板显示。
      detailError: null,
      // ⭐⭐⭐ 8-X: 取明细的窗口里面板必须说"还在取", 不能说"没有动作"。
      loadingTaskDetail: !!taskId,
    })
    if (!taskId) return
    try {
      // 动作账本与状态流转**并行拉**: 详情面板两个区块各读一份,
      // 串行会让慢的那份拖住整个详情出现。
      const [actions, events] = await Promise.all([
        getTaskActions(taskId),
        getTaskEvents(taskId),
      ])
      // ⭐⭐⭐ 8-X: 写回前必须确认「当前选中的还是这个任务」。
      //   详情面板的标题来自 `selected`(按 selectedTaskId 在 tasks 里找),
      //   账本来自 `selectedActions` —— 这是**两个来源**, 而它们必须讲同一个任务。
      //   ⇒ 用户快速点两个任务时, 先发出去的响应可能后到 ⇒ **上一个任务的
      //     动作账本**会被写进**当前选中任务**的账本里。
      //   ⇒ 那是**审计数据串台**: 标题写着任务 B, 账本列的是任务 A 的动作。
      //   ⇒ 落点必须由"这份数据属于谁"决定 —— 与 8-V 的 token 落点同一款纪律。
      if (get().selectedTaskId !== taskId) return
      set({ selectedActions: actions, selectedEvents: events, loadingTaskDetail: false })
    } catch (e: any) {
      // ⭐⭐⭐ 同理: 过期请求的失败不该把错误写到**别人**的面板上。
      if (get().selectedTaskId !== taskId) return
      set({ detailError: e.message, loadingTaskDetail: false })
    }
  },

  createTask: async (data, filter) => {
    await createTask(data)
    // ⭐ 重载必须带着**同一个 filter** —— 无 filter 的刷新会冲掉调用方
    //   正在看的那份口径 (工作台按员工 / 任务台全量)。详见接口处注释。
    await get().loadTasks(filter)
  },

  /**
   * ⭐ 手动驱动任务执行, 跑完**立刻刷任务列表与详情**。
   *
   * 为什么必须刷: 运行会改任务状态(可能一路推到 DONE, 也可能停在
   * WAITING_APPROVAL), 而审批单是**独立资源** —— 任务停下等审批时
   * 审批中心会多出一条待办。不刷的话用户点完"运行"看着状态没变,
   * 只会再点一次(而重复执行是幂等的, 不会出事, 但会让人以为功能坏了)。
   *
   * ⚠️ 顺序: 先刷任务, 再刷审批, 最后刷当前选中任务的详情 ——
   *   与 decide() 相反, 因为这里的状态变化是"任务先动"而不是"审批先动"。
   */
  runTask: async (taskId) => {
    set({ runningTaskId: taskId, actionError: null })
    try {
      const res = await runTask(taskId)
      // ⭐⭐⭐ 8-X: 重载必须带着**当前口径**。
      //   `tasks` 是**共享槽位**(任务台=全量 / 员工工作台=按员工), 无 filter 的
      //   重载会把别人的口径冲掉 ⇒ 员工工作台的「共 N 个任务」徽标退化成「—」,
      //   提示文案也开始说谎。
      //   ⭐ 8-R 当时判断"调用方只有任务台 ⇒ 全量口径 ⇒ 不影响" ——
      //     那是**当时的调用点**, 不是不变式: 口径必须由 store 自己守住,
      //     否则下一个调用点出现时, 错的是**界面**, 而且没有任何测试会红。
      // ⭐⭐⭐ 8-X: 写后刷新**必须发新请求**(force) —— 复用「写之前」那次在飞
      //   请求拿到的会是旧数据 ⇒ 刚停到审批闸上的那条待办不会出现在列表里。
      await get().loadTasks(get().tasksScope ?? undefined)
      await get().loadApprovals(get().approvalsScope?.status ?? 'pending', { force: true })
      if (get().selectedTaskId) await get().selectTask(get().selectedTaskId)
      return res
    } catch (e: any) {
      set({ actionError: e.message })
      throw e
    } finally {
      set({ runningTaskId: null })
    }
  },

  /**
   * ⭐ 批完之后**先刷审批、再刷任务**。
   *   顺序有讲究: 审批列表是"现在还有人等我批吗", 任务列表是"任务现在到哪
   *   哪一步了"。先刷任务会让用户在审批还没消失时短暂看到任务已推进,
   *   像是自己没批成功; 先刷审批则相反 —— 列表先一致, 不会重复批。
   */
  decide: async (approvalId, approve, note) => {
    set({ deciding: approvalId, actionError: null })
    try {
      // ⭐ 返回定案后的审批行, 且**不再吞错** (2026-10-27 走查实测缺陷):
      //   之前吞掉异常并返回 void, 组件只能无条件弹"已批准" —— 后端 403
      //   (自审批) / 过期单 (A4 原样返回) 全被演成成功。状态以
      //   **后端返回的行**为准: expired 时后端 200 但 status='expired'。
      const row = await decideApproval(approvalId, { approve, note })
      // ⭐⭐⭐ 8-X: 写后刷新**必须发新请求**(force) + **带着当前口径** ——
      //   ① force: 复用「写之前」那次在飞请求拿到的会是旧数据
      //      ⇒ 已经定案的那条待办被写回列表 ⇒ 待办永远消不掉。
      //   ② 口径: approvalsScope 记着当前看的是哪个集合, 重载不许换成别的。
      await get().loadApprovals(get().approvalsScope?.status ?? 'pending', { force: true })
      // ⭐⭐⭐ 8-X: 与 runTask 同一款判据 —— 重载带着**当前口径**。
      //   (审批单被定案后任务会推进, 任务列表必须按**看的人的口径**刷新。)
      await get().loadTasks(get().tasksScope ?? undefined)
      if (get().selectedTaskId) await get().selectTask(get().selectedTaskId!)
      return row
    } catch (e: any) {
      set({ actionError: e.message })
      throw e
    } finally {
      set({ deciding: null })
    }
  },
}))
