/**
 * ============================================================
 * taskRunAction.test.tsx — 任务台「运行」入口守卫
 * ============================================================
 *
 * ⭐ 这个文件守的是一次真实的**功能缺口**:
 *
 *   后端一直有 POST /api/tasks/{id}/run(app/tasks/runner.py 的 execute_task
 *   是"任务是一等公民"那条主线的落地点), 但前端 **从来没有任何地方调用过它**
 *   —— `grep -rn "/run" frontend/src` 只有视图路由, 没有 API 调用。
 *
 *   后果不是"少一个按钮", 而是**整条链在浏览器里走不到**:
 *     · 人工建的任务 due_at 为空 → 巡检的 scan_due 只捞"到期"任务,
 *       调度器永远不会捡起它;
 *     · 前端没有运行入口 → 任务永远停在 PENDING(待规划);
 *     · 于是动作总线 / 风险闸 / 审批单 / 审批后恢复, 在浏览器这一层
 *       **全部不可达** —— 审批中心永远只有空态。
 *
 *   也就是说: "员工会干活、要审批"这件事, 后端测得再好, 用户在界面上
 *   也看不到 —— 因为压根没有入口让任务跑起来。
 *
 * 断言纪律: 断言的是**用户看得见的按钮**, 不是 store 里有没有那个方法。
 * (与 employeeActivityBar.test.tsx 同一个教训: 测错了层, 全绿而功能没兑现。)
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import WorkforceView from '../src/components/WorkforceView'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import type { TaskItem } from '../src/api/tasks'

// ⚠️ vi.mock 的工厂会被**提升**到 import 之前, 所以被 mock 的模块必须用
//   vi.hoisted 造出来 —— 否则就是 "Cannot access before initialization"。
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

function task(status: TaskItem['status'], id = 'task_probe'): TaskItem {
  return {
    task_id: id,
    title: `探针任务 ${status}`,
    goal: '列出报销口径并核对',
    acceptance_criteria: '输出口径条目且无报错',
    employee_id: 'finance',
    source: 'manual',
    created_by: 'u1',
    parent_task_id: null,
    status,
    plan_json: '{}',
    result_json: '{}',
    conversation_id: null,
    created_at: '2026-10-20T00:00:00',
    updated_at: '2026-10-20T00:00:00',
    finished_at: null,
  }
}

/** antd 会给双汉字按钮插入空格: 「运行」的可访问名实际是 "运 行"。 */
const RUN_BUTTON = { name: /运\s*行/ }

/**
 * ⭐⭐ 8-O: 夹具从「角色名数组」改成「**权限码数组**」。
 *
 * 前端的能力判断现在按权限码(与后端 app/rbac.py 同一口径)——
 * 角色的形态有两种(系统角色是短名, 自定义角色是 role id),
 * 按角色名判 ⇒ 自定义角色一个能力都判不出来。
 * ⇒ 这里也必须给权限码, 否则夹具与产品契约脱节。
 */
function setup(permissions: string[], status: TaskItem['status'] = 'PENDING') {
  useAuthStore.setState({
    user: { id: 'u1', username: 'probe', team_id: null, roles: ['probe'], permissions },
  })
  useWorkforceStore.setState({
    tasks: [task(status)],
    employees: [],
    approvals: [],
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
    runningTaskId: null,
  })
  // ⚠️ listTasks 必须回**同一批**任务: 组件挂载后 useEffect 会 loadTasks(),
  //   它的返回值直接覆盖 store.tasks —— 回空数组会把刚种下的任务抹掉,
  //   行随之从 DOM 卸载, 于是 fireEvent 点的是一个已脱离文档的节点,
  //   React 的事件委托收不到, 断言就成了"点了没反应"。
  // ⭐ 8-L: 响应体形状已改为 {tasks, total, active_total} (后端补真值)。
  mockApi.listTasks.mockResolvedValue({ tasks: [task(status)], total: 1, active_total: 1 })
  return render(
    <AntApp>
      <WorkforceView />
    </AntApp>,
  )
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  mockApi.listEmployees.mockResolvedValue({ employees: [] })
  mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
  mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockApi.getTaskActions.mockResolvedValue([])
  mockApi.getTaskEvents.mockResolvedValue([])
  mockApi.runTask.mockResolvedValue({ task_id: 'task_probe', status: 'DONE' })
})

describe('任务台的运行入口', () => {
  it('⭐ 有 action:execute 权限的用户能在 PENDING 任务上看到「运行」按钮', async () => {
    setup(['task:read', 'action:execute'])
    await waitFor(() =>
      expect(screen.getByRole('button', RUN_BUTTON)).toBeTruthy(),
    )
  })

  it('⭐ 点击「运行」真的会驱动后端执行(而不是只画个按钮)', async () => {
    setup(['task:read', 'task:create', 'action:execute'])
    const btn = await screen.findByRole('button', RUN_BUTTON)
    fireEvent.click(btn)
    await waitFor(() => {
      expect(mockApi.runTask).toHaveBeenCalledWith('task_probe')
    })
  })

  it('终态任务不再显示「运行」(点了也只会返回 skipped)', async () => {
    setup(['task:read', 'action:execute'], 'DONE')
    await waitFor(() => expect(screen.getByText('探针任务 DONE')).toBeTruthy())
    expect(screen.queryByRole('button', RUN_BUTTON)).toBeNull()
  })

  it('⭐ 没有 action:execute 权限的用户: 既看不到「运行」, 也看不到「新建任务」', async () => {
    setup(['task:read'])
    await waitFor(() => expect(screen.getByText('探针任务 PENDING')).toBeTruthy())
    expect(screen.queryByRole('button', RUN_BUTTON)).toBeNull()
    expect(screen.queryByRole('button', { name: /新\s*建\s*任\s*务/ })).toBeNull()
  })
})
