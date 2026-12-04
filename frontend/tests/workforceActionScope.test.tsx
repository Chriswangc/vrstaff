/**
 * ============================================================
 * workforceActionScope.test.tsx — 任务/审批动作族的「落点」与「口径」守卫
 *                                   (2026-11-01 批次 8-X)
 * ============================================================
 *
 * ⭐⭐⭐ 这一族守的是**两条最容易悄悄坏掉的线**:
 *
 *   ① **落点线** (数据写到哪里):
 *      界面上「任务 B 的标题」和「账本里的动作行」是**两个来源**。
 *      它们必须讲同一个任务 —— 否则那就是**审计数据串台**:
 *      标题写着 B, 账本列的是 A 的工具名/风险档/审批人。
 *      ⇒ 用户看到的"谁做了什么"是错的。
 *      ⇒ 竞态窗口很宽: 用户快速点两个任务, 先发的响应后到就会串。
 *
 *   ② **口径线** (数字是哪个集合的):
 *      `tasks` 是**共享槽位** —— 任务台(全量)与员工工作台(按员工)写同一格。
 *      动作跑完/审批完要重载列表, 而**无 filter 的重载会把别人的口径冲掉**
 *      ⇒ 员工工作台的「共 N 个任务」徽标退化成「—」(8-L 那套同源纪律失效)。
 *
 * ⭐ 为什么 8-R 判定过"不影响"、8-X 还是要改:
 *   8-R 的理由是「调用方只有任务台, 任务台口径本就是全量」。
 *   ⇒ 那是**当时的调用点**, 不是不变式: 口径由 store 自己守住才稳。
 *   ⇒ 本守卫把"重载必须带着当前口径"变成**可执行**的性质。
 *
 * ⭐⭐ 断言纪律:
 *   · 竞态必须**造出来**, 不能靠计时器:
 *     用**可控的 deferred**(测试自己决定哪个响应后到)⇒ 完全确定。
 *   · 断言落在**效果**上(界面上看得见的文字), 不是"源码里有没有某个词"。
 *   · 否定式断言必须**排在肯定式之后** ⇒ 先把状态等定, 再断言"没有"。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

// ⭐⭐ 本文件有**组件级**用例(渲染整套 antd 表格 + 页签)⇒ 单条 2~4 秒。
//   默认 5 秒预算在全量并行(本机空闲内存长期 < 1.1GB)下不够。
vi.setConfig({ testTimeout: 20_000 })

const mockApi = vi.hoisted(() => ({
  listEmployees: vi.fn(),
  listTasks: vi.fn(),
  listApprovals: vi.fn(),
  decideApproval: vi.fn(),
  createTask: vi.fn(),
  runTask: vi.fn(),
  getTaskActions: vi.fn(),
  getTaskEvents: vi.fn(),
}))

vi.mock('../src/api/tasks', () => mockApi)

import WorkforceView from '../src/components/WorkforceView'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import type { TaskActionItem, TaskItem } from '../src/api/tasks'

// ============================================================
// 夹具
// ============================================================

interface Deferred<T> {
  promise: Promise<T>
  resolve: (v: T) => void
  reject: (e: unknown) => void
}

/** 可控的 deferred: 测试自己决定哪个响应**后到**。 */
function deferred<T>(): Deferred<T> {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function task(over: Partial<TaskItem> = {}): TaskItem {
  return {
    task_id: 'task_a',
    title: '报销差旅',
    goal: '',
    acceptance_criteria: '',
    employee_id: 'finance',
    source: 'manual',
    created_by: 'user_admin',
    parent_task_id: null,
    status: 'PENDING',
    plan_json: '',
    result_json: '',
    conversation_id: null,
    created_at: '2026-11-01T00:00:00+00:00',
    updated_at: '2026-11-01T00:00:00+00:00',
    finished_at: null,
    ...over,
  } as TaskItem
}

function action(over: Partial<TaskActionItem> = {}): TaskActionItem {
  return {
    id: 1,
    task_id: 'task_a',
    step_index: 0,
    server_id: 'srv_1',
    tool_name: 'hr_lookup',
    args_json: '{}',
    result_json: '{}',
    status: 'EXECUTED',
    risk_level: 'LOW',
    idempotency_key: 'idem_1',
    created_at: '2026-11-01T00:00:00+00:00',
    ...over,
  } as TaskActionItem
}

/** 界面上**看得见**的全部文本。 */
function visibleText(): string {
  return document.body.textContent ?? ''
}

function resetStore() {
  useWorkforceStore.setState({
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
    // ⭐⭐⭐ 8-X: 明细在飞标志 + **明细失败**与**执行失败**分家。
    loadingTaskDetail: false,
    detailError: null,
    deciding: null,
    runningTaskId: null,
    rosterError: null,
    tasksError: null,
    actionError: null,
    approvalsForbidden: false,
    approvalsLoadError: null,
  })
  useAuthStore.setState({
    user: { id: 'user_admin', username: 'admin', team_id: null, roles: ['admin'] },
  })
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  resetStore()
  mockApi.listEmployees.mockResolvedValue({ employees: [] })
  mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
  mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockApi.getTaskActions.mockResolvedValue([])
  mockApi.getTaskEvents.mockResolvedValue([])
  mockApi.runTask.mockResolvedValue({ task_id: 'task_a', status: 'DONE' })
  mockApi.decideApproval.mockResolvedValue({
    id: 1,
    task_id: 'task_a',
    action_id: 1,
    requested_by: 'other_user',
    status: 'approved',
    decided_by: 'user_admin',
    decision_note: '',
    decided_at: '2026-11-01T00:00:00+00:00',
    expires_at: null,
    created_at: '2026-11-01T00:00:00+00:00',
  })
})

afterEach(() => {
  cleanup()
})

// ============================================================
// 1. 落点线: 账本必须属于**当前选中**的任务
// ============================================================

describe('动作账本的落点 (8-X)', () => {
  it('⭐⭐⭐ 先发的响应后到 ⇒ 上一个任务的账本不得写进当前选中任务', async () => {
    // ⭐ 竞态**造出来**: A 的响应后到, B 的响应先到。
    const gateA = deferred<TaskActionItem[]>()
    const gateB = deferred<TaskActionItem[]>()
    mockApi.getTaskActions.mockImplementation((id: string) =>
      id === 'task_a' ? gateA.promise : gateB.promise,
    )

    const pA = useWorkforceStore.getState().selectTask('task_a')
    const pB = useWorkforceStore.getState().selectTask('task_b')

    // B 先落地
    gateB.resolve([action({ id: 2, task_id: 'task_b' })])
    await pB
    // A 后落地(乱序)
    gateA.resolve([action({ id: 1, task_id: 'task_a' })])
    await pA

    const s = useWorkforceStore.getState()
    expect(s.selectedTaskId).toBe('task_b')
    expect(
      s.selectedActions.map((a) => a.task_id),
      '任务 A 的动作账本被写进了任务 B 的面板 —— 审计数据串台',
    ).toEqual(['task_b'])
  })

  it('⭐⭐⭐ 过期请求的失败不得写到别人的面板上', async () => {
    const gateA = deferred<TaskActionItem[]>()
    mockApi.getTaskActions.mockImplementation((id: string) =>
      id === 'task_a' ? gateA.promise : Promise.resolve([]),
    )

    const pA = useWorkforceStore.getState().selectTask('task_a')
    await useWorkforceStore.getState().selectTask('task_b')

    gateA.reject(new Error('任务 A 的明细取不到'))
    await pA

    expect(
      useWorkforceStore.getState().detailError,
      '任务 A 的失败顶着任务 B 的面板显示 —— 错误串台',
    ).toBeNull()
  })

  it('⭐⭐ 明细取成功 ⇒ 上一个任务的明细错误必须被清掉', async () => {
    mockApi.getTaskActions.mockRejectedValueOnce(new Error('取不到'))
    await useWorkforceStore.getState().selectTask('task_a')
    expect(useWorkforceStore.getState().detailError).toBe('取不到')

    mockApi.getTaskActions.mockResolvedValueOnce([])
    await useWorkforceStore.getState().selectTask('task_b')
    expect(
      useWorkforceStore.getState().detailError,
      '上一个任务的明细错误没有随换任务清掉 —— 下一个任务会显示别人的错',
    ).toBeNull()
  })
})

// ============================================================
// 2. 口径线: 重载必须带着**当前**口径
// ============================================================

describe('动作后的重载口径 (8-X)', () => {
  it('⭐⭐ runTask 重载必须带着当前口径(不许把 tasksScope 冲成全量)', async () => {
    await useWorkforceStore.getState().loadTasks({ employee_id: 'finance' })
    expect(useWorkforceStore.getState().tasksScope).toEqual({
      status: undefined,
      employee_id: 'finance',
    })

    await useWorkforceStore.getState().runTask('task_a')

    const calls = mockApi.listTasks.mock.calls
    expect(calls.length, 'runTask 之后没有重载任务列表').toBeGreaterThan(1)
    expect(
      calls[calls.length - 1][0],
      'runTask 之后用**无 filter** 的口径重载 ⇒ 员工工作台的「共 N 个任务」会退化成「—」',
    ).toEqual({ employee_id: 'finance' })
  })

  it('⭐⭐ decide 重载必须带着当前口径(不许把 tasksScope 冲成全量)', async () => {
    await useWorkforceStore.getState().loadTasks({ employee_id: 'finance' })

    await useWorkforceStore.getState().decide(1, true)

    const calls = mockApi.listTasks.mock.calls
    expect(calls.length, 'decide 之后没有重载任务列表').toBeGreaterThan(1)
    expect(
      calls[calls.length - 1][0],
      'decide 之后用**无 filter** 的口径重载 ⇒ 员工工作台的「共 N 个任务」会退化成「—」',
    ).toEqual({ employee_id: 'finance' })
  })
})

// ============================================================
// 3. 相位线: 「还在取」/「取不到」/「真的没有」必须可区分
// ============================================================

describe('动作账本面板的相位 (8-X)', () => {
  it('⭐⭐⭐ 明细还在取时, 界面不许说「该任务尚未执行任何动作」', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    const gate = deferred<TaskActionItem[]>()
    mockApi.getTaskActions.mockReturnValue(gate.promise)

    render(
      <AntApp>
        <WorkforceView initialTab="tasks" />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())

    fireEvent.click(screen.getByText('报销差旅'))

    // ⭐ 肯定式先落地: 面板确实打开了(任务标题在详情卡里)
    await waitFor(() => expect(visibleText()).toContain('动作账本'))
    // ⭐ 再否定: 在明细还没取到的时候, 不许断言"没有动作"
    expect(
      visibleText(),
      '明细还在取, 界面就断言了「该任务尚未执行任何动作」—— 那是还没取到, 不是没有',
    ).not.toContain('该任务尚未执行任何动作')

    gate.resolve([])
    await waitFor(() => {
      expect(useWorkforceStore.getState().loadingTaskDetail).toBe(false)
    })
    // 真的没有 ⇒ 这时才允许出现那句空态断言
    expect(visibleText()).toContain('该任务尚未执行任何动作')
  })

  it('⭐⭐⭐ 明细取不到时, 界面说「取不到」且**没有**「该任务尚未执行任何动作」', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    mockApi.getTaskActions.mockRejectedValue(new Error('动作明细接口挂了'))

    render(
      <AntApp>
        <WorkforceView initialTab="tasks" />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())

    fireEvent.click(screen.getByText('报销差旅'))

    // ⭐ 肯定式: 「取不到」必须出现在界面上
    await waitFor(
      () => {
        expect(visibleText()).toContain('取不到这份数据')
      },
      { timeout: 10_000 },
    )
    // ⭐ 再否定: 失败态不许退化成空态断言
    expect(
      visibleText(),
      '明细取不到却显示「该任务尚未执行任何动作」—— 界面在断言一件假的事',
    ).not.toContain('该任务尚未执行任何动作')
  })
})

// ============================================================
// 5. 写后的刷新: 不得被「写之前在飞的请求」吞掉
// ============================================================

describe('审批写后刷新的竞态 (8-X)', () => {
  /**
   * ⭐ 竞态**造出来**: 第一次请求**不返回**(它就是「写之前就在飞」的那次),
   *   第二次请求立即返回(那是写之后的刷新)。
   *   ⇒ 全程确定, 不靠计时器。
   */
  function twoStepListApprovals() {
    const gate = deferred<{ approvals: unknown[]; total: number }>()
    let call = 0
    mockApi.listApprovals.mockImplementation(() => {
      call += 1
      return call === 1
        ? gate.promise
        : Promise.resolve({ approvals: [], total: 0 })
    })
    return gate
  }

  it('⭐⭐⭐ 写操作之后的刷新必须发**新请求**(不被写之前在飞的那次吞掉)', async () => {
    const gate = twoStepListApprovals()

    const first = useWorkforceStore.getState().loadApprovals('pending')
    await useWorkforceStore.getState().decide(1, true)

    const calls = mockApi.listApprovals.mock.calls.length
    // ⭐ 先收尾(把那个还挂着的请求放掉), **再**断言 ——
    //   否则断言一红, 那个 promise 就永远挂着, 锁留在 store 里,
    //   后面几条用例会被它的残留污染 ⇒ 一处红变成一片红。
    gate.resolve({ approvals: [], total: 0 })
    await first

    expect(
      calls,
      '写之后的刷新没有发出新请求 ⇒ 它复用了「写之前」那次在飞请求 ⇒ 拿到的是旧数据 ⇒ 待办永远消不掉',
    ).toBe(2)
  })

  it('⭐⭐⭐ 旧响应晚到时不得覆盖新数据(旧数据会把已定案的审批单写回待办)', async () => {
    const gate = twoStepListApprovals()

    const first = useWorkforceStore.getState().loadApprovals('pending')
    await useWorkforceStore.getState().decide(1, true)

    // ⭐ 旧响应**晚到**: 它带的是「还没定案」时的旧列表
    gate.resolve({ approvals: [{ id: 1, status: 'pending' }], total: 1 })
    await first

    expect(
      useWorkforceStore.getState().approvals,
      '过期响应把旧数据写回了列表 ⇒ 已经定案的审批单又出现在待办里',
    ).toEqual([])
  })
})

// ============================================================
// 6. 界面不许许诺做不到的事
// ============================================================

describe('批准之后的反馈必须跟着真实结果走 (8-X)', () => {
  it('⭐⭐⭐ 恢复执行失败 ⇒ 界面不许说「已批准, 任务将自动继续执行」', async () => {
    mockApi.listApprovals.mockResolvedValue({
      approvals: [
        {
          id: 1,
          task_id: 'task_a',
          action_id: 1,
          requested_by: 'other_user',
          requested_by_name: '李四',
          status: 'pending',
          decided_by: null,
          decided_by_name: null,
          decision_note: null,
          decided_at: null,
          expires_at: null,
          created_at: '2026-11-01T00:00:00+00:00',
          task_title: '报销差旅',
        },
      ],
      total: 1,
    })
    // ⭐ 后端定案成功但**恢复执行失败**: 它把失败放在 resume.error 里回来。
    mockApi.decideApproval.mockResolvedValue({
      id: 1,
      task_id: 'task_a',
      action_id: 1,
      requested_by: 'other_user',
      status: 'approved',
      decided_by: 'user_admin',
      decision_note: '',
      decided_at: '2026-11-01T00:00:00+00:00',
      expires_at: null,
      created_at: '2026-11-01T00:00:00+00:00',
      task_title: '报销差旅',
      resume: { error: 'RuntimeError: 图执行失败' },
    })

    render(
      <AntApp>
        <WorkforceView initialTab="approvals" />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())

    fireEvent.click(screen.getByLabelText('批准'))

    // ⭐ 肯定式: 如实说"批准了, 但没跑起来 + 原因"
    await waitFor(
      () => {
        expect(visibleText()).toContain('但任务没有自动继续执行')
      },
      { timeout: 10_000 },
    )
    // ⭐ 再否定: 不许出现那句**无条件**的许诺
    expect(
      visibleText(),
      '恢复执行失败了, 界面还在说「已批准, 任务将自动继续执行」—— 界面许诺做不到的事',
    ).not.toContain('已批准, 任务将自动继续执行')
  })
})
