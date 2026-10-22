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

interface WorkforceState {
  employees: EmployeeItem[]
  tasks: TaskItem[]
  approvals: ApprovalItem[]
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
  error: string | null

  loadRoster: () => Promise<void>
  loadTasks: (filter?: { status?: string; employee_id?: string }) => Promise<void>
  loadApprovals: (status?: string) => Promise<void>
  selectTask: (taskId: string | null) => Promise<void>
  createTask: (data: Parameters<typeof createTask>[0]) => Promise<void>
  runTask: (taskId: string) => Promise<RunTaskResult>
  decide: (approvalId: number, approve: boolean, note?: string) => Promise<void>
}

export const useWorkforceStore = create<WorkforceState>((set, get) => ({
  employees: [],
  tasks: [],
  approvals: [],
  selectedTaskId: null,
  selectedActions: [],
  selectedEvents: [],
  loadingRoster: false,
  loadingTasks: false,
  loadingApprovals: false,
  deciding: null,
  runningTaskId: null,
  error: null,

  loadRoster: async () => {
    set({ loadingRoster: true, error: null })
    try {
      const res = await listEmployees()
      set({ employees: res.employees, loadingRoster: false })
    } catch (e: any) {
      set({ loadingRoster: false, error: e.message })
    }
  },

  loadTasks: async (filter) => {
    set({ loadingTasks: true, error: null })
    try {
      set({ tasks: await listTasks(filter), loadingTasks: false })
    } catch (e: any) {
      set({ loadingTasks: false, error: e.message })
    }
  },

  loadApprovals: async (status = 'pending') => {
    set({ loadingApprovals: true, error: null })
    try {
      set({ approvals: await listApprovals(status), loadingApprovals: false })
    } catch (e: any) {
      set({ loadingApprovals: false, error: e.message })
    }
  },

  selectTask: async (taskId) => {
    set({ selectedTaskId: taskId, selectedActions: [], selectedEvents: [] })
    if (!taskId) return
    try {
      // 动作账本与状态流转**并行拉**: 详情面板两个区块各读一份,
      // 串行会让慢的那份拖住整个详情出现。
      const [actions, events] = await Promise.all([
        getTaskActions(taskId),
        getTaskEvents(taskId),
      ])
      set({ selectedActions: actions, selectedEvents: events })
    } catch (e: any) {
      set({ error: e.message })
    }
  },

  createTask: async (data) => {
    await createTask(data)
    await get().loadTasks()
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
    set({ runningTaskId: taskId, error: null })
    try {
      const res = await runTask(taskId)
      await get().loadTasks()
      await get().loadApprovals()
      if (get().selectedTaskId) await get().selectTask(get().selectedTaskId)
      return res
    } catch (e: any) {
      set({ error: e.message })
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
    set({ deciding: approvalId, error: null })
    try {
      await decideApproval(approvalId, { approve, note })
      await get().loadApprovals()
      await get().loadTasks()
      if (get().selectedTaskId) await get().selectTask(get().selectedTaskId!)
    } catch (e: any) {
      set({ error: e.message })
    } finally {
      set({ deciding: null })
    }
  },
}))
