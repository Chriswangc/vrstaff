/**
 * =================================================================
 * tests/countThreeState.test.tsx — 计数的**三态**在页签标签上的落地 (2026-11-02 批次 8-AB)
 * =================================================================
 * 为什么要有这一组:
 *
 *   8-AB 的静态扫 + 浏览器级探针抓到两个**实测**缺陷 (不是推演):
 *
 *   ① 员工工作台「任务 (0)」与正文「取不到这份数据」**同屏打架**
 *      (EmployeeWorkspace.tsx): store 失败时把 total **清零**却仍记着 scope
 *      ⇒ `myTaskTotal = 0` ⇒ 旧写法 `myTaskTotal ?? '—'` 显示「任务 (0)」,
 *      而同一块面板的正文正在说「取不到这份数据」
 *      ⇒ 用户读成"这个员工没有任务" ⇒ 于是**再派一单**
 *      (8-T 当初修的正是这个后果 —— 修了正文, 漏了页签标签)。
 *
 *   ② 任务台「任务台 (0)」/「任务台 (—)」
 *      (WorkforceView.tsx): 旧写法 `taskPhase === 'error' ? '—' : store.tasksTotal`
 *      · **加载中**走 else 分支 ⇒ 显示 store 初始值 **0**
 *        ⇒ "还没取过"被渲染成"真的是 0" (§172 的两个状态被压成一个)
 *      · **取不到**显示 '—' ⇒ 而 '—' 是"还没取到"的语言
 *        ⇒ "取过了但取挂了"被说成"还没取到" (同样违反 §172)
 *
 * ⭐⭐ 这一组钉的是**渲染出来的字**, 不是机制:
 *   断言"页签上写着什么", 不断言"组件调了哪个函数" ——
 *   那样写会把守卫钉在实现上, 换个实现方式就假红 (AGENTS.md: 断言针对效果)。
 *
 * ⭐⭐ 三态各是什么 (规则只写一处: fetchState.ts 的 countLabel()):
 *   · error    ⇒ '?'  —— 取到了但取挂了(用户该知道并能重试)
 *   · loading  ⇒ '—'  —— 还在取(还没有数)
 *   · 真值     ⇒ N   —— 真的是这个数(**0 也是真话**)
 *
 * ⭐⭐⭐ 只守否定式是不够的 (AGENTS.md):
 *   每条"不许显示 0"的断言都必须配一条**正对照**("真的是 0 时就该显示 0"),
 *   否则一条把 countLabel 整个改成 '—' 的变异也能骗过前四条。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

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
import WorkforceView from '../src/components/WorkforceView'
import EmployeeWorkspace from '../src/components/EmployeeWorkspace'
import type { EmployeeItem } from '../src/api/tasks'

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'hr_assistant',
    display_name: '人力助理',
    status: 'idle',
    capabilities: [],
    ...over,
  } as EmployeeItem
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
    approvalsScope: null,
    approvalsForbidden: false,
    approvalsLoadError: null,
    loadingTasks: false,
    loadingApprovals: false,
    loadingRoster: false,
    deciding: null,
    runningTaskId: null,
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
// ① 员工工作台的任务页签
// ============================================================

describe('员工工作台的任务页签计数', () => {
  it('⭐⭐⭐ 取不到时必须写「任务 (?)」—— 绝不写「任务 (0)」', async () => {
    // ⭐ 失败态要**从接口制造**: 组件挂载时会自己 loadTasks(),
    //   所以是 listTasks 挂掉, 而不是往 store 里塞标志位
    //   (AGENTS.md: 夹具的复位清单要跟着 store 的失败标志走 ——
    //    8-AB 没有新增 store 标志, 所以复位清单不变)。
    mockApi.listTasks.mockRejectedValue(new Error('接口挂了'))

    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )

    // ⭐ 异步值必须用会重试的断言 (waitFor) —— 组件先渲染再拿到失败。
    await waitFor(() => expect(screen.getByText(/任务 \(\?\)/)).toBeTruthy())
    // ⭐⭐ 同屏自相矛盾的另一半: 绝不能同时写「任务 (0)」。
    expect(screen.queryByText(/任务 \(0\)/)).toBeNull()
  })

  it('⭐⭐ 真的是 0 时必须写「任务 (0)」—— 正对照 (不许把 0 也抹成问号)', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })

    render(
      <AntApp>
        <EmployeeWorkspace employee={employee()} />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText(/任务 \(0\)/)).toBeTruthy())
    // ⭐ 反向否定: 真的 0 时不许写成「?」(那会把"确实没有"说成"取不到")。
    expect(screen.queryByText(/任务 \(\?\)/)).toBeNull()
  })
})

// ============================================================
// ② 任务台页签
// ============================================================

describe('任务台页签计数', () => {
  it('⭐⭐⭐ 取不到时必须写「任务台 (?)」—— 不是「—」(那是"还没取到"的语言)', async () => {
    mockApi.listTasks.mockRejectedValue(new Error('接口挂了'))

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText(/任务台 \(\?\)/)).toBeTruthy())
    // ⭐ 「取不到」不许退化成「—」—— 两者是两个状态 (§172)。
    expect(screen.queryByText(/任务台 \(—\)/)).toBeNull()
    expect(screen.queryByText(/任务台 \(0\)/)).toBeNull()
  })

  it('⭐⭐ 还在取的时候必须写「任务台 (—)」—— 绝不写「任务台 (0)」', async () => {
    // ⭐ 让 listTasks **卡住不返回** ⇒ store 停在 loadingTasks=true
    //   ⇒ 断的是"还没取过"这个状态, 不是"取不到"。
    let release!: (value: unknown) => void
    const gate = new Promise((resolve) => {
      release = resolve
    })
    mockApi.listTasks.mockReturnValue(gate)

    try {
      render(
        <AntApp>
          <WorkforceView />
        </AntApp>,
      )
      await waitFor(() => expect(screen.getByText(/任务台 \(—\)/)).toBeTruthy())
      // ⭐⭐ "还没取过"被渲染成"真的是 0" ⇒ 用户以为一台任务都没有。
      expect(screen.queryByText(/任务台 \(0\)/)).toBeNull()
    } finally {
      // ⭐ 收尾: 放掉挂着的请求, 别把 pending 状态留给后面的用例。
      release({ tasks: [], total: 0, active_total: 0 })
    }
  })

  it('⭐⭐ 真的是 0 时必须写「任务台 (0)」—— 正对照 (不许把 0 也抹成占位)', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText(/任务台 \(0\)/)).toBeTruthy())
    expect(screen.queryByText(/任务台 \(\?\)/)).toBeNull()
    expect(screen.queryByText(/任务台 \(—\)/)).toBeNull()
  })
})
