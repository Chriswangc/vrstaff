/**
 * ============================================================
 * degradedTaskVisibility.test.tsx — 带降级的任务在任务卡上看得见
 * ============================================================
 *
 * 批次: P1 · 2026-12-04
 * PRD:  dev-team/prd-vrstaff-degraded-task-status-2026-12-04.md
 *
 * ⭐⭐ 为什么要有这一组:
 *   C2 给普通员工路径补墙钟预算后, 步数用满从「抛异常 ⇒ 任务 FAILED ⇒
 *   用户只见『服务暂时不可用』」改成「单趟作答 + 降级记录 + 答案正文前置说明」。
 *   于是同一件事在界面上的两句话互相矛盾:
 *     · 任务卡状态列: DONE
 *     · 答案正文:     「工具调用未完成」
 *   降级明细此前只经 trace span 暴露 ⇒ 任务列表页**无从知道**这次是打折完成的。
 *
 * 这一组钉住修完之后的**用户可见那一侧**:
 *   D-1 DONE + 有降级 ⇒ 任务卡出现「有降级」标记
 *   D-2 DONE + 无降级 ⇒ **不得**出现标记(反向: 别把降级做成"总是显示")
 *   D-3 FAILED + 有降级 ⇒ **不得**出现标记(降级 ≠ 失败; 状态标签已说没成)
 *   D-4 任务台表与员工工作台任务表 ⇒ 同一份数据**同一个口径**
 *   D-5 详情面板 ⇒ 降级清单(阶段 + 原因), 条数与降级条数相等; 无降级时**不留空壳**
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import WorkforceView from '../src/components/WorkforceView'
import EmployeeWorkspace from '../src/components/EmployeeWorkspace'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import type { TaskItem, EmployeeItem } from '../src/api/tasks'

// ⚠️ vi.mock 必须排在被 mock 模块的 import **之前**,
//   vi.hoisted 把 mock 工厂提到文件顶, 否则会 "Cannot access before initialization"。
const mockApi = vi.hoisted(() => ({
  listEmployees: vi.fn(),
  listTasks: vi.fn(),
  listApprovals: vi.fn(),
  decideApproval: vi.fn(),
  createTask: vi.fn(),
  runTask: vi.fn(),
  getTaskActions: vi.fn(),
  getTaskEvents: vi.fn(),
  getEmployeeProfile: vi.fn(),
  listConversations: vi.fn(),
  getConversations: vi.fn(),
  sendMessage: vi.fn(),
  abortStream: vi.fn(),
  getChatState: vi.fn(),
}))

vi.mock('../src/api/tasks', () => mockApi)

const DEGRADATION = { stage: 'tool_loop', reason: '步数用满, 工具调用未完成' }

function resultJson(degradations?: unknown[]): string {
  return JSON.stringify(
    degradations === undefined ? { answer: '答案' } : { answer: '答案', degradations },
  )
}

function task(
  status: TaskItem['status'],
  opts: { id?: string; employee?: string; degradations?: unknown[] } = {},
): TaskItem {
  const {
    id = 'task_degraded_probe',
    employee = 'finance',
    degradations,
  } = opts
  return {
    task_id: id,
    title: `探针任务 ${status}`,
    goal: '列出报销口径并核对',
    acceptance_criteria: '输出口径条目且无报错',
    employee_id: employee,
    source: 'manual',
    created_by: 'u1',
    parent_task_id: null,
    status,
    plan_json: '{}',
    result_json: resultJson(degradations),
    conversation_id: null,
    created_at: '2026-12-04T00:00:00',
    updated_at: '2026-12-04T00:00:00',
    finished_at: null,
  }
}

const EMPLOYEE: EmployeeItem = {
  employee_id: 'finance',
  display_name: '财务专员',
  title: '财务专员',
  node: 'finance_employee',
  handoff_targets: [],
  description: '报销与发票',
  avatar: 'finance',
} as EmployeeItem

function seed(tasks: TaskItem[]) {
  useAuthStore.setState({
    user: { id: 'u1', username: 'probe', team_id: null, roles: ['probe'], permissions: ['task:read'] },
  })
  useWorkforceStore.setState({
    tasks,
    employees: [EMPLOYEE],
    approvals: [],
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
    runningTaskId: null,
  })
  // ⚠️ listTasks 必须回**同一批**任务: 组件挂载后 useEffect 会 loadTasks(),
  //   它的返回值直接覆盖 store.tasks ⇒ 回别的集合会把刚种下的任务抹掉。
  mockApi.listTasks.mockResolvedValue({ tasks, total: tasks.length, active_total: tasks.length })
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  mockApi.listEmployees.mockResolvedValue({ employees: [EMPLOYEE] })
  mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
  mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockApi.getTaskActions.mockResolvedValue([])
  mockApi.getTaskEvents.mockResolvedValue([])
  mockApi.runTask.mockResolvedValue({ task_id: 'task_degraded_probe', status: 'DONE' })
})

describe('任务卡的降级可见性', () => {
  it('⭐ D-1 DONE + 有降级 ⇒ 任务卡上出现「有降级」标记', async () => {
    seed([task('DONE', { degradations: [DEGRADATION] })])
    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('探针任务 DONE')).toBeTruthy())
    expect(screen.getByTestId('task-degraded-badge')).toBeTruthy()
    expect(screen.getByTestId('task-degraded-badge').textContent).toContain('有降级')
  })

  it('⭐ D-2 反向: DONE 但没有降级 ⇒ 不得出现标记', async () => {
    seed([task('DONE')])
    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('探针任务 DONE')).toBeTruthy())
    expect(screen.queryByTestId('task-degraded-badge')).toBeNull()
  })

  it('⭐ D-3 反向: FAILED 即便带降级也不标(降级 ≠ 失败)', async () => {
    seed([task('FAILED', { degradations: [DEGRADATION] })])
    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('探针任务 FAILED')).toBeTruthy())
    expect(screen.queryByTestId('task-degraded-badge')).toBeNull()
  })

  it('⭐ D-4 员工工作台的任务表用**同一个口径**显示降级标记', async () => {
    seed([task('DONE', { degradations: [DEGRADATION] })])
    render(
      <AntApp>
        <EmployeeWorkspace employee={EMPLOYEE} />
      </AntApp>,
    )
    // ⚠️ 员工工作台默认页签是「对话」, 任务表在「任务」页签里 ⇒ 必须先切过去。
    const tasksTab = await screen.findByRole('tab', { name: /任\s*务/ })
    fireEvent.click(tasksTab)
    await waitFor(() => expect(screen.getByText('探针任务 DONE')).toBeTruthy())
    const badge = screen.getByTestId('task-degraded-badge')
    expect(badge.textContent).toContain('有降级')
  })

  it('⭐ D-5 详情面板列出降级明细(阶段 + 原因), 条数相等', async () => {
    seed([task('DONE', { degradations: [DEGRADATION, { stage: 'retrieval', reason: 'BM25 未命中' }] })])
    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('探针任务 DONE')).toBeTruthy())
    fireEvent.click(screen.getByText('探针任务 DONE'))

    await waitFor(() => expect(screen.getByTestId('task-degradation-list')).toBeTruthy())
    const list = screen.getByTestId('task-degradation-list')
    expect(list.textContent).toContain('tool_loop')
    expect(list.textContent).toContain('步数用满')
    expect(list.textContent).toContain('retrieval')
    expect(list.querySelectorAll('.task-degradation-item').length).toBe(2)
  })

  it('⭐ D-5 反向: 没有降级 ⇒ 详情里不留空壳降级区', async () => {
    seed([task('DONE')])
    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('探针任务 DONE')).toBeTruthy())
    fireEvent.click(screen.getByText('探针任务 DONE'))
    await waitFor(() => expect(screen.getByText('动作账本 — 探针任务 DONE')).toBeTruthy())
    expect(screen.queryByTestId('task-degradation-list')).toBeNull()
  })
})
