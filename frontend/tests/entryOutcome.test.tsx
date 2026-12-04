/**
 * ============================================================
 * entryOutcome.test.tsx — 「入口存在」不等于「事情会发生」
 *   （2026-10-31 批次 8-R）
 * ============================================================
 *
 * ⭐⭐⭐ 这个文件存在的理由是一次**结构性的**覆盖缺口, 不是一条孤立缺陷:
 *
 *   前几批 (8-O/8-P/8-Q) 修的都是「界面上那**一句话**是不是真的」——
 *   显示的是不是后端生效的那份、会不会许诺做不到的事、同一份数据的
 *   几个渲染点是不是同一口径。
 *
 *   而这一批盯的是**更靠下的一层**: **点下去之后到底发生了什么**。
 *   那一层此前完全没有守卫:
 *     · 「交办任务」按钮 —— 浏览器级零覆盖 (workspace.spec.ts 里
 *       "交办任务" 一个字都没出现过);
 *     · 点「创建」之后 —— 界面**没有任何反馈** (没有 toast, 弹窗直接关);
 *     · 创建失败时 —— `onOk` **没有 try/catch** ⇒ 403/500 静默,
 *       弹窗卡住, 用户面对的是"点了没反应";
 *     · 没有 task:create 的用户 —— 照样看得见这个按钮, 点了必然 403
 *       (后端 POST /api/tasks 是硬门, app/api/tasks.py);
 *     · 交办成功后 —— `store.createTask` 用**无 filter** 的 loadTasks
 *       覆写共享槽位, 把工作台的「按员工」口径冲掉 ⇒ 徽标从
 *       「共 N 个任务」退化成「—」, 提示文案谎称「正在取这个员工的任务…」
 *       (其实请求早就结束了)。
 *
 *   ⇒ 也就是说: 这一条链上**四**个环节各自都能坏, 而坏掉的形态全都是
 *     **静默**的 —— 界面不报错, 只是什么都不发生。
 *
 * ⚠️ 断言纪律:
 *   · 断言的是**用户看得见的东西** (按钮在不在 / toast 有没有),
 *     不是 store 里有没有那个方法 (8-M 那次翻车的教训: 测错了层,
 *     全绿而功能没兑现)。
 *   · 「重载必须带着 filter」这一条断言在**调用参数**上 ——
 *     因为"工作台的计数会不会退化"是这条性质的**后果**, 后果由
 *     另一条用例(计数不退化)守着。
 *   · 表单校验失败**不许**弹错误 toast: antd 已经在字段上标红了,
 *     再弹一个就是把"你没填完"说成"系统出错了"。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

// ⚠️ 本文件要渲染整套 antd 页签 + 弹窗 + 表格, 且有多步交互
//   ⇒ 单条实测 3~9 秒。默认 5 秒在**全量并行**下不够
//   (displayNames.test.tsx 已实测过同样的抖动)。真挂死的用例仍会快速暴露。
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

/**
 * ⚠️ ChatWindow 被**替身**掉。
 *
 * 本文件守的是工作台的「任务」页签, 而 ChatWindow 会把整条
 * @ant-design/x + antd 链拖进来 —— 实测单条用例多花 5~6 秒,
 * 整文件 60 秒+ (与本文件断言的性质**无关**)。
 * ⇒ 用替身把它摘掉: 让本文件跑得快, 也不受那条链的抖动影响。
 *
 * ⚠️ 这不是"测错了层": 替身只替掉**对话**页签, 本文件断言的
 *   (权限门控 / 交办反馈 / 重载口径) 全在**任务**页签里。
 */
vi.mock('../src/components/ChatWindow', () => ({
  default: () => <div data-testid="chat-window-stub" />,
}))

import EmployeeWorkspace from '../src/components/EmployeeWorkspace'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import type { EmployeeItem, TaskItem } from '../src/api/tasks'

// ============================================================
// 夹具
// ============================================================

const EMP_ID = 'hr_assistant'

function task(over: Partial<TaskItem> = {}): TaskItem {
  return {
    task_id: 'task_8r_probe',
    title: '既有任务',
    goal: '',
    acceptance_criteria: '',
    employee_id: EMP_ID,
    source: 'manual',
    created_by: 'u1',
    parent_task_id: null,
    status: 'PENDING',
    plan_json: '',
    result_json: '',
    conversation_id: null,
    created_at: '2026-10-31T00:00:00',
    updated_at: '2026-10-31T00:00:00',
    finished_at: null,
    ...over,
  } as TaskItem
}

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: EMP_ID,
    display_name: '人力助理',
    title: '人事行政专员',
    node: 'A',
    handoff_targets: [],
    description: '',
    avatar: 'hr_assistant',
    status: 'idle',
    capabilities: [],
    ...over,
  } as EmployeeItem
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
    tasksScope: { status: undefined, employee_id: undefined },
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
    runningTaskId: null,
    loadingTasks: false,
    // ⭐ 批次 8-T: 错误分域 (rosterError / tasksError / actionError)。
    rosterError: null,
    tasksError: null,
    actionError: null,
  })
}

function setPermissions(permissions: string[]) {
  useAuthStore.setState({
    user: { id: 'u1', username: 'probe', team_id: null, roles: ['probe'], permissions },
  })
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  resetStore()
  mockApi.listEmployees.mockResolvedValue({ employees: [employee()] })
  mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
  mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockApi.getTaskActions.mockResolvedValue([])
  mockApi.getTaskEvents.mockResolvedValue([])
  mockApi.createTask.mockResolvedValue(task({ task_id: 'task_8r_new' }))
})

/**
 * 渲染工作台并**点进「任务」页签**。
 *
 * ⚠️ 必须点页签: antd Tabs 默认只渲染激活页签的 children, 而「交办任务」
 *   按钮与任务空态都在**任务**页签里 —— 不点就会得到"元素不存在"的假红。
 */
async function openWorkspace() {
  render(
    <AntApp>
      <EmployeeWorkspace employee={employee()} />
    </AntApp>,
  )
  const tab = await screen.findByRole('tab', { name: /任务/ })
  fireEvent.click(tab)
  await waitFor(() => expect(screen.getByRole('tab', { name: /任务/ })).toBeTruthy())
}

/** 打开「交办任务」弹窗并填好标题, 返回弹窗里的「创建」按钮。 */
async function fillAssignDialog(title = '8R 探针任务'): Promise<HTMLElement> {
  const openBtn = await screen.findByRole('button', { name: /交办任务/ })
  fireEvent.click(openBtn)

  const input = await screen.findByPlaceholderText('例如：整理本周工单超时原因')
  fireEvent.change(input, { target: { value: title } })

  // ⚠️ antd 会给双汉字按钮插入空格 ⇒ 「创建」的可访问名实际是 "创 建"。
  const ok = await screen.findByRole('button', { name: /创\s*建/ })
  return ok
}

// ============================================================
// 一、权限门控: 别给注定失败的按钮
// ============================================================

describe('交办任务入口 · 权限门控', () => {
  it('⭐⭐ 没有 task:create 的用户看不到「交办任务」按钮', async () => {
    setPermissions(['task:read'])
    await openWorkspace()

    expect(
      screen.queryByRole('button', { name: /交办任务/ }),
      '没有 task:create 的用户看见了「交办任务」 ⇒ 点它必然拿到 403',
    ).toBeNull()
  })

  it('⭐⭐ 没有 task:create 时, 空态文案不许提到那个按钮', async () => {
    // ⚠️ 这条是 8-P「界面不许许诺做不到的事」的同族:
    //   空态写着"点右上角「交办任务」派第一个活给他", 而那个按钮
    //   对没有权限的人**根本不存在** ⇒ 界面在指一条死路。
    // ⚠️ 必须让这个员工**一个任务都没有** ⇒ 空态才会渲染出来。
    //   有任务时走的是"共 N 个任务"那条分支, 空态文案根本不挂载。
    setPermissions(['task:read'])
    mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
    await openWorkspace()

    await waitFor(() =>
      expect(visibleText()).toContain('还没有交办过任务'),
    )
    expect(
      visibleText(),
      '空态文案提到了一个用户点不到的按钮 ⇒ 界面在指一条死路',
    ).not.toContain('点右上角「交办任务」')
  })

  it('⭐ 有 task:create 的用户看得见「交办任务」按钮', async () => {
    setPermissions(['task:read', 'task:create'])
    await openWorkspace()

    expect(
      await screen.findByRole('button', { name: /交办任务/ }),
      '有 task:create 的用户看不到「交办任务」 ⇒ 入口被误杀了',
    ).toBeTruthy()
  })

  it('⭐⭐ 有 task:create 时, 空态**必须**提到那个按钮(两个口径不互相顶替)', async () => {
    // ⚠️ 只守"不许出现"是不够的 —— 把 CTA 整段删掉也能通过那条断言。
    //   ⇒ 必须同时守"该出现时它出现", 两个口径**互补不顶替**。
    setPermissions(['task:read', 'task:create'])
    mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
    await openWorkspace()

    await waitFor(() => expect(visibleText()).toContain('还没有交办过任务'))
    expect(
      visibleText(),
      '有权限的用户看不到派单引导 ⇒ 空态没有告诉他下一步该做什么',
    ).toContain('点右上角「交办任务」')
  })
})

// ============================================================
// 二、交办之后: 事情真的发生了吗
// ============================================================

describe('交办任务 · 后果必须看得见', () => {
  it('⭐⭐ 交办成功后必须有成功提示(不是静默关掉弹窗)', async () => {
    setPermissions(['task:read', 'task:create'])
    await openWorkspace()

    const ok = await fillAssignDialog()
    fireEvent.click(ok)

    const toast = await screen.findByText(/已交办给/)
    expect(toast.textContent ?? '', '找到的那条 toast 里没有成功语义').toContain('已交办给')
    // 后端真的被调到了
    await waitFor(() => expect(mockApi.createTask).toHaveBeenCalled())
  })

  it('⭐⭐⭐ 交办后的重载必须带着 employee_id(不许冲掉工作台的口径)', async () => {
    setPermissions(['task:read', 'task:create'])
    await openWorkspace()

    const before = mockApi.listTasks.mock.calls.length
    const ok = await fillAssignDialog()
    fireEvent.click(ok)

    await waitFor(() => expect(mockApi.listTasks.mock.calls.length).toBeGreaterThan(before))

    // ⭐⭐ 判据是"**每一次** listTasks 都带着 filter", 不是"至少有一次":
    //   挂载时的那次本来就带 filter; 若创建后的那次**不带**,
    //   store.tasksScope 会被清成空 scope ⇒ 工作台的计数退化成「—」。
    const calls = mockApi.listTasks.mock.calls
    for (const [arg] of calls) {
      expect(
        arg,
        '有一次任务列表请求没带 employee_id ⇒ 工作台的「按员工」口径被冲掉了',
      ).toEqual({ employee_id: EMP_ID })
    }
  })

  it('⭐⭐ 交办失败必须报错(不许静默卡住)', async () => {
    setPermissions(['task:read', 'task:create'])
    mockApi.createTask.mockRejectedValue(new Error('后端说不行'))
    await openWorkspace()

    const ok = await fillAssignDialog()
    fireEvent.click(ok)

    const toast = await screen.findByText(/交办失败/)
    expect(toast.textContent ?? '').toContain('后端说不行')
    // ⭐ 失败时弹窗**不许**关 —— 关掉等于"当成成功了"
    expect(
      screen.queryByRole('button', { name: /创\s*建/ }),
      '创建失败后弹窗被关掉了 ⇒ 用户以为派单成功了',
    ).toBeTruthy()
  })

  it('⭐ 表单没填完不许弹错误提示(别把"没填"说成"系统错了")', async () => {
    setPermissions(['task:read', 'task:create'])
    await openWorkspace()

    // 只点开弹窗, **不填标题** ⇒ antd 的字段校验会拒绝
    const openBtn = await screen.findByRole('button', { name: /交办任务/ })
    fireEvent.click(openBtn)
    const ok = await screen.findByRole('button', { name: /创\s*建/ })
    fireEvent.click(ok)

    await waitFor(() => expect(mockApi.createTask).not.toHaveBeenCalled())

    // ⭐⭐⭐ 8-AD: 这里原来**漏了一步等待** ⇒ 这条用例其实**守不住**。
    //
    //   形态: 断言跑在 `waitFor(createTask 未被调用)` 之后**立刻**执行,
    //   而那个 waitFor 的断言**第一 tick 就成立**(它本来就没被调用)
    //   ⇒ 断言发生在「校验失败」这件事**还没落到 DOM** 的时候。
    //   ⭐ 8-AD 探针实测(同一场景四个时间点读 DOM):
    //       t0 点击后立刻        → 没有错误 toast
    //       t1 原来断言的时刻    → 没有错误 toast   ← 用例在这里下结论
    //       t2 字段错误已渲染    → **有**错误 toast
    //       t3 再等 300ms        → **有**错误 toast
    //   ⇒ 也就是说: 产品**真的坏了**(toast 弹出来了), 这条用例**照样绿**
    //     ⇒ **假阴性** —— 「看起来在守」与「真的在守」不是一回事。
    //
    //   修法: 先等 antd 把**字段错误**渲染出来 —— 那是「校验确实失败了」
    //   的确定信号(探针实测: 错误 toast 与字段错误在**同一批**更新里出现)
    //   ⇒ 等到它就等于等到了那一批 ⇒ 再断言没有错误 toast 才算数。
    //
    //   ⚠️ 同文件那条「交办失败必须报错」用的是 `findByText(/交办失败/)`
    //     ⇒ 它**会等** ⇒ 同一个文件里两条 toast 断言原本就不一致。
    await waitFor(() =>
      expect(
        visibleText(),
        '表单没填完 ⇒ antd 必须把标题字段标红(否则说明校验压根没跑)',
      ).toContain('请填写任务标题'),
    )
    expect(
      visibleText(),
      '表单没填完却弹了错误提示 ⇒ 把"你没填完"说成了"系统出错了"',
    ).not.toContain('交办失败')
  })
})
