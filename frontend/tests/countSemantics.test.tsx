/**
 * =================================================================
 * tests/countSemantics.test.tsx — 全站「计数 / 信号」口径 (2026-10-30 批次 8-L)
 * =================================================================
 * 为什么要有这一组:
 *
 *   这一批是**逐个数一遍全站计数口径**的审查 —— 关注
 *   「界面声称的集合」与「后端真实统计的范围」是否一致。
 *   后端探针实测(backend/tests/zzprobe_counts.py)抓到 4 个真缺陷, 全部是
 *   "**界面显示的数, 其实是另一个集合的数**":
 *
 *   ① 任务/审批徽标封顶在 50:
 *      GET /api/tasks 与 /api/approvals 是 limit=50 的裸 list, 无 total
 *      ⇒ 前端只能拿 .length 当"总数" ⇒ 真实 60 条时界面写「任务台 (50)」。
 *   ② trace「近 30 天」名不副实:
 *      trace 保留期只有 7 天 ⇒ 30 天窗口后 23 天恒为空。
 *   ③ 大盘「文档总数」两个口径: 大盘 4 / 文档页 3 (权限过滤不同)。
 *   ④ 大盘同屏三个"提问量"三个范围 (KPI 全量 / 趋势 30 天 / 热点采样 5000)。
 *
 *   ⭐ 这一组钉的是**界面读哪个数**, 不是"数字是多少":
 *   钉数字会随数据变而假红; 钉"读哪个字段"才是不动的东西。
 *   (AGENTS.md: 断言针对**效果**而非机制)
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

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

import { useWorkforceStore } from '../src/stores/workforce'
import { useChatStore } from '../src/stores/chat'
import { useDrawerStore } from '../src/stores/drawer'
import MessageDock from '../src/components/MessageDock'
import NotificationDrawer from '../src/components/NotificationDrawer'
import WorkforceView from '../src/components/WorkforceView'
import EmployeeWorkspace from '../src/components/EmployeeWorkspace'
import type { ApprovalItem, EmployeeItem, TaskItem } from '../src/api/tasks'
import { badgeText } from './helpers/countBadge'

// ============================================================
// 夹具
// ============================================================

function approval(over: Partial<ApprovalItem> = {}): ApprovalItem {
  return {
    id: 1,
    task_id: 'task_1',
    action_id: 1,
    requested_by: 'u1',
    status: 'pending',
    decided_by: null,
    decision_note: null,
    decided_at: null,
    expires_at: null,
    created_at: '2026-01-01T00:00:00',
    ...over,
  } as ApprovalItem
}

function task(over: Partial<TaskItem> = {}): TaskItem {
  return {
    task_id: 'task_1',
    title: '任务',
    goal: '',
    acceptance_criteria: '',
    employee_id: 'hr_assistant',
    source: 'manual',
    created_by: 'u1',
    parent_task_id: null,
    status: 'PENDING',
    plan_json: '',
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00',
    ...over,
  } as TaskItem
}

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'hr_assistant',
    display_name: '人力助理',
    status: 'idle',
    capabilities: [],
    ...over,
  } as EmployeeItem
}

/** 造"已加载一页 50 行, 真实总数 137"的任务集合 */
function manyTasks(n: number): TaskItem[] {
  return Array.from({ length: n }, (_, i) =>
    task({ task_id: `task_${i}`, title: `任务${i}` }),
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  useChatStore.setState({ isStreaming: false })
  useDrawerStore.setState({ kind: null, payload: {} })
  useWorkforceStore.setState({
    employees: [],
    tasks: [],
    tasksTotal: 0,
    tasksActiveTotal: 0,
    tasksScope: null,
    approvals: [],
    approvalsTotal: 0,
    // ⭐ 8-P: 审批数带**口径** —— 口径不是 pending 就不显示「待批 N」。
    approvalsScope: null,
    approvalsForbidden: false,
    approvalsLoadError: null,
    loadingTasks: false,
    loadingApprovals: false,
    loadingRoster: false,
    deciding: null,
    runningTaskId: null,
    // ⭐ 批次 8-T: 错误**分域** (rosterError / tasksError / actionError) ——
    //   以前只有一个共用的 `error`, 6 个操作都往里写, 没有任何组件读它。
    rosterError: null,
    tasksError: null,
    actionError: null,
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
  })
  mockApi.listEmployees.mockResolvedValue({ employees: [] })
  mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
  mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockApi.getTaskActions.mockResolvedValue([])
  mockApi.getTaskEvents.mockResolvedValue([])
})

// ============================================================
// ① store: total 必须与 tasks 同源同 scope
// ============================================================

describe('store 的计数必须来自后端真值', () => {
  it('⭐ listTasks 的 total 与 active_total 必须原样落到 store', async () => {
    mockApi.listTasks.mockResolvedValue({
      tasks: manyTasks(50),
      total: 137,
      active_total: 9,
    })
    await useWorkforceStore.getState().loadTasks()
    const s = useWorkforceStore.getState()
    expect(s.tasksTotal).toBe(137)
    expect(s.tasksActiveTotal).toBe(9)
    expect(s.tasks.length).toBe(50)
  })

  it('⭐ listApprovals 的 total 必须落到 store', async () => {
    mockApi.listApprovals.mockResolvedValue({
      approvals: [approval()],
      total: 137,
    })
    await useWorkforceStore.getState().loadApprovals()
    expect(useWorkforceStore.getState().approvalsTotal).toBe(137)
  })

  it('⭐⭐ total 不许由前端自己数出来 (拿 .length 顶替 total 就是 G-14 的病根)', async () => {
    // 后端说 137, 但只给了 1 行 —— 若前端拿 length 顶替, 这个数就是 1
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 137 })
    await useWorkforceStore.getState().loadApprovals()
    const s = useWorkforceStore.getState()
    expect(s.approvalsTotal).not.toBe(s.approvals.length)
    expect(s.approvalsTotal).toBe(137)
  })

  it('⭐ 加载失败时 total 必须归零 (不能留着上一次的旧值)', async () => {
    useWorkforceStore.setState({ approvalsTotal: 137 })
    mockApi.listApprovals.mockRejectedValue(new Error('挂了'))
    await useWorkforceStore.getState().loadApprovals()
    expect(useWorkforceStore.getState().approvalsTotal).toBe(0)
  })

  it('⭐ scope 必须与数据同一次请求产生 (共享槽位的归属标记)', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [], total: 5, active_total: 2 })
    await useWorkforceStore.getState().loadTasks({ employee_id: 'hr_assistant' })
    expect(useWorkforceStore.getState().tasksScope).toEqual({
      status: undefined,
      employee_id: 'hr_assistant',
    })
  })
})

// ============================================================
// ② MessageDock 角标
// ============================================================

describe('MessageDock 的待审批角标', () => {
  it('⭐ 角标 = 后端总数, 不是已加载行的条数', () => {
    useWorkforceStore.setState({
      approvals: [approval({ id: 1 })],
      approvalsTotal: 137,
      // ⭐ 8-P: 角标数带**口径** —— 口径不是 pending 就不显示这个数。
      approvalsScope: { status: 'pending' },
    })
    render(<MessageDock />)
    // ⭐ antd 把多位数按位拆进多个 span ⇒ getByText('137') 匹配不到,
    //   必须读徽标的整段文字 (见 tests/helpers/countBadge.ts)。
    expect(badgeText(screen.getByTestId('message-dock-fab'))).toBe('137')
  })
})

// ============================================================
// ③ 通知抽屉「待我审批」计数
// ============================================================

describe('通知抽屉的待我审批计数', () => {
  it('⭐ 计数 = 后端总数', async () => {
    // ⭐ 8-P: 抽屉挂载时会自己 loadApprovals() ⇒ 夹具必须让**接口**返回同一个
    //   总数, 否则那一趟会把 total 冲成 0(断言就变成测竞态了)。
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 137 })
    useWorkforceStore.setState({
      approvals: [approval({ id: 1 })],
      approvalsTotal: 137,
      // ⭐ 口径: 这个数是「pending 集合」的总数
      approvalsScope: { status: 'pending' },
    })
    render(
      <AntApp>
        <NotificationDrawer />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('137')).toBeTruthy())
  })
})

// ============================================================
// ⑥ 前端不许把窗口天数写死 (第二份真相源)
// ============================================================

const SRC_DIR = join(__dirname, '..', 'src')

/** 递归收集 src 下的所有源码文件 (含 .ts/.tsx)。 */
function sourceFiles(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      out.push(...sourceFiles(full))
    } else if (/\.(ts|tsx)$/.test(entry)) {
      out.push(full)
    }
  }
  return out
}

describe('窗口天数不许写死在前端', () => {
  it('⭐ src 里不得出现写死的「近 N 天」(JSX 文本 / 模板字符串)', () => {
    const offenders: string[] = []
    for (const file of sourceFiles(SRC_DIR)) {
      const code = readFileSync(file, 'utf-8')
      // ⚠️ 只认 **JSX 文本**与**模板字符串**里的写死天数:
      //   注释里提到「近 30 天」(解释为什么不能写死)是允许的, 甚至是必须的 ——
      //   真正要禁止的是**渲染出来**的那个字面量。
      const jsxText = />\s*近 \d+ 天/g
      const template = /`近 \d+ 天/g
      if (jsxText.test(code) || template.test(code)) {
        offenders.push(file.replace(SRC_DIR, 'src'))
      }
    }
    expect(
      offenders,
      `这些文件把窗口天数写死了: ${offenders.join(', ')} —— ` +
        '后端窗口一改, 界面就在撒谎(8-L 的 trace「近 30 天」就是这么来的)',
    ).toEqual([])
  })
})

// ============================================================
// ④ 任务台页签徽标
// ============================================================

describe('任务台页签徽标', () => {
  it('⭐ 徽标 = 后端总数, 不是已加载行的条数', async () => {
    mockApi.listTasks.mockResolvedValue({
      tasks: manyTasks(50),
      total: 137,
      active_total: 9,
    })
    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText(/任务台 \(137\)/)).toBeTruthy())
  })
})

// ============================================================
// ⑤ 员工工作台: scope 绑定 + 「共 N 个任务，其中 M 个进行中」
// ============================================================

describe('员工工作台的任务计数', () => {
  /**
   * ⭐ 任务页签默认**不是激活页签** (默认停在"对话") ⇒ 它的 children 根本没挂载。
   *   ⇒ 断言页签**内容**之前必须先点进那个页签。
   *   (这不是产品缺陷: antd Tabs 只渲染激活页签的内容, 省渲染是对的。)
   */
  async function openTasksTab() {
    const tab = await screen.findByText(/任务 \(/)
    fireEvent.click(tab)
    return tab
  }

  it('⭐ scope 匹配时显示后端总数与后端给的进行中数', async () => {
    mockApi.listTasks.mockResolvedValue({
      tasks: [task({ employee_id: 'hr_assistant' })],
      total: 137,
      active_total: 9,
    })
    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText(/任务 \(137\)/)).toBeTruthy())
    await openTasksTab()
    // ⭐ N 与 M 同源 ⇒ 互相验算对得上
    expect(screen.getByText(/共 137 个任务，其中 9 个进行中/)).toBeTruthy()
  })

  it('⭐⭐ scope 不匹配时显示"—", 绝不显示属于别的集合的数', async () => {
    // store 里装的是"另一个集合"(全量)的数
    useWorkforceStore.setState({
      tasks: [task({ employee_id: 'it_support' })],
      tasksTotal: 500,
      tasksActiveTotal: 40,
      tasksScope: { status: undefined, employee_id: 'it_support' },
    })
    // ⭐ 让本员工的任务请求**永不返回** ⇒ scope 永远对不上 ⇒ 断言的是
    //   "取到本员工任务之前不许借用别的集合的数", 而不是竞态里的巧合。
    //   (否则请求一 resolve scope 就对齐了, 断言会变成"碰巧没赶上"。)
    mockApi.listTasks.mockReturnValue(new Promise(() => {}))
    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )
    // ⭐ 还没取到这个员工的任务 ⇒ 显示"—"(而不是 500)
    await waitFor(() => expect(screen.getByText(/任务 \(—\)/)).toBeTruthy())
    expect(screen.queryByText(/共 500 个任务/)).toBeNull()
    // 进到任务页签 ⇒ 内容也必须是不含别人数字的占位文案
    await openTasksTab()
    expect(screen.getByText(/正在取这个员工的任务/)).toBeTruthy()
    expect(screen.queryByText(/500 个任务/)).toBeNull()
  })

  it('⭐ 进行中数不许由前端在已加载行里数 (那是被截断的数)', async () => {
    mockApi.listTasks.mockResolvedValue({
      tasks: manyTasks(50).map((t) => ({ ...t, employee_id: 'hr_assistant' })),
      total: 137,
      active_total: 9,
    })
    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText(/任务 \(137\)/)).toBeTruthy())
    await openTasksTab()
    // ⭐ 50 行全是 PENDING(非终态) ⇒ 前端自己数会得到 50; 后端给的是 9
    expect(screen.getByText(/其中 9 个进行中/)).toBeTruthy()
    expect(screen.queryByText(/其中 50 个进行中/)).toBeNull()
  })
})
