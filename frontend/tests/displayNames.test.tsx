/**
 * ============================================================
 * displayNames.test.tsx — 界面不许把系统内部标识当人话显示
 * ============================================================
 *
 * 缺陷背景 (2026-10-30 批次 8-N):
 *   界面把**内部标识/原始枚举**直接摆给读者看 ——
 *     · 审批中心「发起人」= 裸 user_id
 *     · 审批中心「任务」  = 裸 task_id
 *     · 动作账本「审批人」= 裸 approved_by
 *     · 动作账本「结果」  = 原始英文枚举(EXECUTED / PENDING_APPROVAL / …)
 *     · 员工工作台「结果」= 同样
 *     · 状态流转 Timeline 的 actor = 裸 id(user:xxx / employee:hr / system)
 *     · 任务台「来源」    = 原始 manual | event | schedule | demo
 *
 *   ⇒ 同一张表里「状态」列已经是中文、「发起人」列却是裸 id = **同表两个口径**。
 *
 * ⭐ 断言纪律:
 *   · 断言的是**界面上看得见的文本**, 不是"后端返回了什么字段" ——
 *     后端补了字段但界面没改用, 界面上仍然是裸 id, 那缺陷就没修掉。
 *   · ⭐ 断言"**裸 id 不在界面上**"(而不是"人名在界面上"):
 *     前者对"同时显示两者"也成立; 后者会被"人名和 id 一起摆出来"骗过。
 *   · 不写死中文措辞作断言对象时, 断言落在**形态**上:
 *     英文枚举原文(EXECUTED)必须消失, 而不是"必须出现『已执行』这四个字"。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

// ⭐⭐ 本文件的用例要渲染**整套 antd 表格 + 页签 + 抽屉**, 且要
//   「跨任务流水默认折叠 ⇒ 必须点开任务行」这类多步交互
//   ⇒ 单条实测 3~9 秒。
//   ⚠️ 默认的 5 秒预算在**全量并行**下不够(实测 2026-10-30 批次 8-O:
//   全量跑时「跨任务的动作流水页签」那条用了 9181ms ⇒ 超时失败;
//   单独跑则 2.8s 通过 ⇒ 是**机器内存压力下的抖动**, 不是产品回归)。
//   ⇒ 这里**只给本文件**放宽到 20s, 其余文件仍用默认 5s
//   (真挂死的用例仍然快速暴露, 不会被这个宽松预算掩盖)。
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
import EmployeeWorkspace from '../src/components/EmployeeWorkspace'
import OrchestrationPage from '../src/components/pages/OrchestrationPage'
import { buildGraphStatsTitle } from '../src/components/graphStatsTitle'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import type {
  ApprovalItem,
  EmployeeItem,
  TaskActionItem,
  TaskEventItem,
  TaskItem,
} from '../src/api/tasks'

// ============================================================
// 夹具
// ============================================================

const RAW_USER_ID = 'user_a1b2c3d4e5f6'
const RAW_TASK_ID = 'task_9f8e7d6c5b4a'
const RAW_ACTION_ID = 'user_ffeeddccbbaa'

function approval(over: Partial<ApprovalItem> = {}): ApprovalItem {
  return {
    id: 1,
    task_id: RAW_TASK_ID,
    action_id: 1,
    requested_by: RAW_USER_ID,
    requested_by_name: 'zhangsan',
    status: 'pending',
    decided_by: null,
    decided_by_name: null,
    decision_note: null,
    decided_at: null,
    expires_at: null,
    created_at: '2026-10-30T00:00:00+00:00',
    task_title: '报销差旅',
    ...over,
  } as ApprovalItem
}

function task(over: Partial<TaskItem> = {}): TaskItem {
  return {
    task_id: RAW_TASK_ID,
    title: '报销差旅',
    goal: '',
    acceptance_criteria: '',
    employee_id: 'hr_assistant',
    source: 'manual',
    created_by: RAW_USER_ID,
    parent_task_id: null,
    status: 'PENDING',
    plan_json: '',
    result_json: '',
    conversation_id: null,
    created_at: '2026-10-30T00:00:00+00:00',
    updated_at: '2026-10-30T00:00:00+00:00',
    finished_at: null,
    ...over,
  } as TaskItem
}

function action(over: Partial<TaskActionItem> = {}): TaskActionItem {
  return {
    id: 1,
    task_id: RAW_TASK_ID,
    step_index: 0,
    server_id: 'ext_finance',
    tool_name: 'create_reimbursement',
    args_json: '{}',
    risk_level: 'EXTERNAL',
    status: 'EXECUTED',
    idempotency_key: 'k1',
    result_json: '{}',
    error: null,
    approved_by: RAW_ACTION_ID,
    approved_by_name: 'lisi',
    approved_at: '2026-10-30T00:01:00+00:00',
    created_at: '2026-10-30T00:00:00+00:00',
    executed_at: '2026-10-30T00:01:00+00:00',
    ...over,
  } as TaskActionItem
}

function event(over: Partial<TaskEventItem> = {}): TaskEventItem {
  return {
    id: 1,
    task_id: RAW_TASK_ID,
    from_status: 'PENDING',
    to_status: 'PLANNING',
    actor: `user:${RAW_USER_ID}`,
    actor_name: 'zhangsan',
    reason: '人工推进',
    created_at: '2026-10-30T00:00:00+00:00',
    ...over,
  } as TaskEventItem
}

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'hr_assistant',
    display_name: '人力助理',
    title: '人力助理',
    node: 'A',
    handoff_targets: [],
    description: '',
    avatar: 'hr_assistant',
    status: 'idle',
    capabilities: [],
    ...over,
  } as EmployeeItem
}

/** 界面上**看得见**的全部文本(含 tooltip 里已渲染的部分)。 */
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
    // ⭐ 8-P: 审批数带**口径**(approvalsScope) —— 复位时必须一起清
    approvalsScope: null,
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
    loadingRoster: false,
    loadingTasks: false,
    loadingApprovals: false,
    deciding: null,
    runningTaskId: null,
    // ⭐ 批次 8-T: 错误分域 (rosterError / tasksError / actionError)。
    rosterError: null,
    tasksError: null,
    actionError: null,
    approvalsForbidden: false,
    approvalsLoadError: null,
  })
  useAuthStore.setState({
    user: { id: RAW_USER_ID, username: 'zhangsan', team_id: null, roles: ['admin'] },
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
})

afterEach(() => {
  cleanup()
})

// ============================================================
// 1. 审批中心: 发起人 / 任务 —— 不得出现裸 id
// ============================================================

describe('审批中心: 人名与标题, 不是裸 id', () => {
  it('⭐⭐ 发起人显示人名, 裸 user_id 不得出现在界面上', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 1 })

    render(
      <AntApp>
        <WorkforceView initialTab="approvals" />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('zhangsan')).toBeTruthy())
    expect(
      visibleText(),
      '裸 user_id 出现在界面上 —— 发起人列仍在显示内部标识',
    ).not.toContain(RAW_USER_ID)
  })

  it('⭐⭐ 任务列显示标题, 裸 task_id 不得出现在界面上', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 1 })

    render(
      <AntApp>
        <WorkforceView initialTab="approvals" />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())
    expect(
      visibleText(),
      '裸 task_id 出现在界面上 —— 任务列仍在显示内部标识',
    ).not.toContain(RAW_TASK_ID)
  })

  it('⭐ 后端没解析出来时回落成原始值, 而不是显示空白', async () => {
    mockApi.listApprovals.mockResolvedValue({
      approvals: [approval({ requested_by_name: null })],
      total: 1,
    })

    render(
      <AntApp>
        <WorkforceView initialTab="approvals" />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText(RAW_USER_ID)).toBeTruthy())
  })
})

// ============================================================
// 2. 任务台: 来源列 —— 不得出现原始枚举
// ============================================================

describe('任务台: 来源列是人话', () => {
  it('⭐⭐ 来源列不得显示原始枚举 manual', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())
    expect(
      visibleText(),
      '来源列显示的是原始枚举 manual —— 同表「状态」列已是中文, 这是同表两个口径',
    ).not.toContain('manual')
  })
})

// ============================================================
// 3. 动作账本: 结果 / 审批人
// ============================================================

describe('动作账本: 结果与审批人', () => {
  it('⭐⭐ 结果列不得显示原始英文枚举', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    mockApi.getTaskActions.mockResolvedValue([action()])

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())
    fireEvent.click(screen.getByText('报销差旅'))

    await waitFor(() => expect(screen.getByText('create_reimbursement')).toBeTruthy())
    expect(
      visibleText(),
      '动作结果列显示的是原始枚举 EXECUTED —— 同表「风险」列已是中文',
    ).not.toContain('EXECUTED')
  })

  it('⭐⭐ 审批人列显示人名, 裸 id 不得出现在界面上', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    mockApi.getTaskActions.mockResolvedValue([action()])

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())
    fireEvent.click(screen.getByText('报销差旅'))

    await waitFor(() => expect(screen.getByText('lisi')).toBeTruthy())
    expect(
      visibleText(),
      '裸 approved_by 出现在界面上 —— 审批人列仍在显示内部标识',
    ).not.toContain(RAW_ACTION_ID)
  })
})

// ============================================================
// 4. 员工工作台: 状态流转的 actor
// ============================================================

describe('员工工作台: 状态流转的操作者', () => {
  it('⭐⭐ 时间线显示人名, 裸 actor 不得出现在界面上', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedEvents: [event()],
    })

    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )

    // ⚠ 默认停在「对话」页签 —— 任务页签的 children 不挂载,
    //   不先点页签就断言, 会得到"内容不存在"的假红。
    const taskTab = await screen.findByRole('tab', { name: /任务/ })
    fireEvent.click(taskTab)

    // ⚠ 断言落在**可见文本**上, 而不是 getByText('zhangsan'):
    //   时间线那一格的文本被拆成两个 span("规划中" + "· zhangsan"),
    //   getByText 精确匹配不到 —— 那会是"断言写错"的假红, 不是产品缺陷。
    await waitFor(() => expect(visibleText()).toContain('zhangsan'))
    expect(
      visibleText(),
      '裸 actor 出现在界面上 —— 状态流转仍在显示内部标识',
    ).not.toContain(`user:${RAW_USER_ID}`)
  })

  it('⭐ 动作账本的结果列不得显示原始英文枚举', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedActions: [action()],
    })

    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )

    const taskTab = await screen.findByRole('tab', { name: /任务/ })
    fireEvent.click(taskTab)

    await waitFor(() => expect(screen.getByText('create_reimbursement')).toBeTruthy())
    expect(
      visibleText(),
      '员工工作台的动作结果列显示的是原始枚举 EXECUTED',
    ).not.toContain('EXECUTED')
  })

  it('⭐⭐ 跨任务的动作流水页签: 结果列也不得显示原始英文枚举', async () => {
    // ⚠ 员工工作台有**两个**动作表: 任务页签里的「动作账本」与第三个页签
    //   「动作账本」(跨任务流水)。两个都漏就会"修了一处、另一处照旧"。
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    mockApi.getTaskActions.mockResolvedValue([action()])

    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )

    const tabs = await screen.findAllByRole('tab')
    const ledgerTab = tabs.find((t) => (t.textContent || '').includes('动作账本'))!
    fireEvent.click(ledgerTab)
    // ⚠ 跨任务流水里每个任务是**折叠**的 —— 动作表要点开任务行才挂载。
    //   不点这一步就断言, 得到的是"断言写错"的假红, 不是产品缺陷。
    const expandBtn = await screen.findByRole('button', { name: /报销差旅/ })
    fireEvent.click(expandBtn)

    await waitFor(() => expect(screen.getByText('create_reimbursement')).toBeTruthy())
    expect(
      visibleText(),
      '跨任务动作流水的「结果」列显示的是原始枚举 EXECUTED',
    ).not.toContain('EXECUTED')
  })
})

// ============================================================
// 5. 编排页: ActionBus 审计流水
// ============================================================

describe('编排页的 ActionBus 审计流水', () => {
  it('⭐⭐ 「结局」列不得显示原始英文枚举', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedActions: [action()],
      selectedEvents: [event()],
    })

    render(
      <AntApp>
        <OrchestrationPage initialTab="audit" />
      </AntApp>,
    )

    // ⚠ 工具列渲染的是「server_id · tool_name」**拼在一个 span 里**
    //   (如 "ext_finance · create_reimbursement") ⇒ getByText 的整串精确匹配
    //   匹配不上 ⇒ 用正则做子串匹配, 否则是"断言写错"的假红。
    await waitFor(() => expect(screen.getByText(/create_reimbursement/)).toBeTruthy())
    expect(
      visibleText(),
      '编排页的「结局」列显示的是原始枚举 EXECUTED —— 同表「风险档」列已是中文',
    ).not.toContain('EXECUTED')
  })

  it('⭐⭐ 事件流水里的操作者显示人名, 裸 actor 不得出现', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedActions: [action()],
      selectedEvents: [event()],
    })

    render(
      <AntApp>
        <OrchestrationPage initialTab="audit" />
      </AntApp>,
    )

    await waitFor(() => expect(visibleText()).toContain('zhangsan'))
    expect(
      visibleText(),
      '编排页的事件流水显示的是裸 actor —— 内部标识被摊给了读者',
    ).not.toContain(`user:${RAW_USER_ID}`)
  })
})

// ============================================================
// 5.1 ⭐⭐⭐ 2026-10-31 批次 8-Q: 状态流转的**状态**也必须中文
// ============================================================
//
// 缺陷背景:
//   8-N 修了状态流转里的**actor**(裸 id → 人名), 8-O 补上了第三个渲染点;
//   但**状态枚举**从来没被管过 ⇒ 编排页一直摊的是裸英文(PLANNED → RUNNING),
//   而任务台与员工工作台都走中文标签表 ⇒ 同一条时间线, 两个口径。
//
// ⭐ 为什么必须是**效果级**断言(渲染后看界面), 而不是源码扫描:
//   · 字段名 `status` 跨族重载(审批的 pending/approved/rejected/expired
//     vs 任务的 PENDING/PLANNING/… vs 员工的 busy/idle)
//     ⇒ 源码层面分不出"这个 .status 是哪一族的";
//   · 状态标签表在哪、怎么用, 源码扫描只能看"有没有 import",
//     抓不到"import 了但没用在这一处"。
//
// ⭐ 断言纪律: 断言「**裸枚举不在界面上**」(而不是"必须出现『执行中』") ——
//   前者对"中文和英文同时摆出来"也成立。

/** 状态流转事件的**唯一取值**: 故意挑两个全局唯一的枚举, 免得断言串味。 */
const RAW_FROM_STATUS = 'EXECUTING'
const RAW_TO_STATUS = 'VERIFYING'

describe('状态流转: 状态枚举必须是中文 (8-Q G-44)', () => {
  it('⭐⭐⭐ 任务台的状态流转: 裸英文状态不得出现在界面上', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedEvents: [
        event({ from_status: RAW_FROM_STATUS, to_status: RAW_TO_STATUS }),
      ],
    })

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() =>
      expect(visibleText()).toContain('验收中'),
    )
    expect(
      visibleText(),
      '任务台的状态流转摊的是裸英文状态枚举 —— 状态列与动作列两个口径',
    ).not.toContain(RAW_FROM_STATUS)
    expect(
      visibleText(),
      '任务台的状态流转摊的是裸英文状态枚举 —— 状态列与动作列两个口径',
    ).not.toContain(RAW_TO_STATUS)
    expect(
      visibleText(),
      '任务台的状态流转没有显示中文状态 ⇒ 标签表没生效',
    ).toContain('执行中')
  })

  it('⭐⭐⭐ 员工工作台的状态流转: 裸英文状态不得出现在界面上', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedEvents: [
        event({ from_status: RAW_FROM_STATUS, to_status: RAW_TO_STATUS }),
      ],
    })

    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )

    // ⚠ 默认停在「对话」页签 —— 任务页签的 children 不挂载。
    const taskTab = await screen.findByRole('tab', { name: /任务/ })
    fireEvent.click(taskTab)

    // ⚠ 员工工作台只渲染 `to_status`(**不渲染 from_status, 也不渲染 reason**)
    //   ⇒ 锚点必须落在 to_status 的中文标签上, 否则会得到"断言写错"的假红。
    await waitFor(() => expect(visibleText()).toContain('验收中'))
    expect(
      visibleText(),
      '员工工作台的状态流转摊的是裸英文状态枚举',
    ).not.toContain(RAW_TO_STATUS)
    expect(
      visibleText(),
      '员工工作台的状态流转摊的是裸英文状态枚举',
    ).not.toContain(RAW_FROM_STATUS)
  })

  it('⭐⭐⭐ 编排页的事件流水: 裸英文状态不得出现在界面上 (8-Q 的活缺陷)', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    useWorkforceStore.setState({
      selectedTaskId: RAW_TASK_ID,
      selectedActions: [action()],
      selectedEvents: [
        event({ from_status: RAW_FROM_STATUS, to_status: RAW_TO_STATUS }),
      ],
    })

    render(
      <AntApp>
        <OrchestrationPage initialTab="audit" />
      </AntApp>,
    )

    await waitFor(() => expect(visibleText()).toContain('验收中'))
    expect(
      visibleText(),
      '编排页的事件流水摊的是裸英文状态枚举 (PLANNED → RUNNING 那种) —— ' +
        '同一条时间线, 任务台与员工工作台都已是中文',
    ).not.toContain(RAW_FROM_STATUS)
    expect(
      visibleText(),
      '编排页的事件流水摊的是裸英文状态枚举 (PLANNED → RUNNING 那种) —— ' +
        '同一条时间线, 任务台与员工工作台都已是中文',
    ).not.toContain(RAW_TO_STATUS)
    expect(
      visibleText(),
      '编排页的事件流水没有显示中文状态 ⇒ 标签表没生效',
    ).toContain('执行中')
  })
})

// ============================================================
// 5.2 ⭐⭐⭐ 8-Q: 审批**状态**的 toast 也不许摊裸英文枚举
// ============================================================
//
// 缺陷背景: 审批中心点「批准」但后端返回的不是 approved/expired 时,
// toast 写的是「审批单当前状态: pending, 未变更」—— 裸英文枚举;
// 而同一个审批状态在通知抽屉里走的是 APPROVAL_LABELS(「待审批」)。
// ⇒ 同一份数据, 两个口径。⇒ 一并由本条钉住。

describe('审批状态的对外文案 (8-Q G-45/G-46)', () => {
  it('⭐⭐⭐ 审批状态未变更时, toast 必须显示中文而不是裸英文枚举', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 1 })
    // ⚠ 后端返回的不是 approved / expired ⇒ 走进「未变更」那条分支
    //   (那条分支以前直接插值 row.status ⇒ 摊的是裸英文)。
    mockApi.decideApproval.mockResolvedValue(approval({ status: 'pending' }))

    render(
      <AntApp>
        <WorkforceView initialTab="approvals" />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())
    fireEvent.click(screen.getByLabelText('批准'))

    const toast = await screen.findByText(/未变更/)
    const text = toast.textContent ?? ''
    // ⭐ 先证明断言落到了那个 toast 上(否则下面全是空断言)。
    expect(text, '没有找到那条 toast ⇒ 断言落空').toContain('未变更')
    expect(
      text,
      '审批 toast 摊的是裸英文枚举 pending —— 同一个状态在通知抽屉里是中文',
    ).not.toContain('pending')
    expect(text, '审批 toast 必须显示中文状态').toContain('待审批')
  })

  it('⭐⭐ 拒绝后的 toast 不得出现裸英文动作枚举', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 1 })
    mockApi.decideApproval.mockResolvedValue(approval({ status: 'rejected' }))

    render(
      <AntApp>
        <WorkforceView initialTab="approvals" />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('报销差旅')).toBeTruthy())
    fireEvent.click(screen.getByLabelText('拒绝'))

    const toast = await screen.findByText(/动作状态将标记为/)
    const text = toast.textContent ?? ''
    expect(text, '没有找到那条 toast ⇒ 断言落空').toContain('动作状态将标记为')
    expect(
      text,
      '拒绝 toast 里出现了裸英文动作枚举 REJECTED —— 动作结果列早已是中文',
    ).not.toContain('REJECTED')
  })
})

// ============================================================
// 5. G-19: 图谱工具条的"全量"口径
// ============================================================

describe('图谱统计的"全量"口径 (G-19)', () => {
  it('⭐⭐ 截断时必须说清"只加载了前 N 个", 不得写「全量」', () => {
    const title = buildGraphStatsTitle({
      node_count: 300,
      edge_count: 512,
      total_node_count: 1234,
      truncated: true,
    })
    expect(title).toContain('1234')
    expect(title).toContain('300')
    expect(title, '截断时不得把截断后的数说成「全量」').not.toContain('全量')
  })

  it('⭐⭐ 总数算不出来时必须说「未知」, 不得编一个数', () => {
    const title = buildGraphStatsTitle({
      node_count: 300,
      edge_count: 512,
      total_node_count: null,
      truncated: null,
    })
    expect(title).toContain('未知')
    expect(title, '总数未知时不得声称「全量」').not.toContain('全量')
  })

  it('⭐ title 里的节点数必须是 total_node_count, 不是 node_count', () => {
    // ⚠ 这条专门钉"title 用的是**真实总数**" —— 即使两个数不一致,
    //   界面也必须显示 total 那个(node_count 是截断后的数)。
    const title = buildGraphStatsTitle({
      node_count: 195,
      edge_count: 42,
      total_node_count: 200,
      truncated: false,
    })
    expect(title).toContain('200')
    expect(title, 'title 必须用真实总数, 不能用截断后的加载数').not.toContain('195')
    expect(title).toContain('42')
  })
})
