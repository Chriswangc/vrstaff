/**
 * approvalDecideFeedback.test.ts — 审批决定必须把**真实结果**交给 UI
 *
 * 守的性质 (2026-10-27 浏览器走查实测缺陷, 两层叠加):
 *   ① store.decide 吞掉一切异常并返回 void → 组件只能无条件弹
 *      "已批准, 任务将自动继续执行"; 后端 403 (自审批拦截) 被演成成功。
 *   ② 过期审批单: 后端 A4 语义原样返回 status='expired' (HTTP 200),
 *      旧代码照样弹成功 toast —— 界面在说谎。
 *
 * 修后契约: decide 返回后端定案后的审批行; 失败时抛出 (组件负责提示)。
 * 能红的证明: 把 store.decide 改回"吞错 + 返回 void", 前两条用例即红
 * (返回值从 undefined 变成行 / throw 变成静默)。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const decideApprovalMock = vi.fn()
const loadApprovalsMock = vi.fn(async () => {})
const loadTasksMock = vi.fn(async () => {})
const selectTaskMock = vi.fn(async () => {})

vi.mock('../src/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/tasks')>()
  return {
    ...actual,
    decideApproval: (...args: unknown[]) => decideApprovalMock(...args),
  }
})

import { useWorkforceStore } from '../src/stores/workforce'

function seedState() {
  useWorkforceStore.setState({
    approvals: [],
    tasks: [],
    deciding: null,
    // ⭐ 批次 8-T: 错误分域 (rosterError / tasksError / actionError)。
    rosterError: null,
    tasksError: null,
    actionError: null,
    selectedTaskId: null,
    // loadApprovals / loadTasks / selectTask 由 mock 替换, 只验证"被调用"
    loadApprovals: loadApprovalsMock,
    loadTasks: loadTasksMock,
    selectTask: selectTaskMock,
  } as Partial<ReturnType<typeof useWorkforceStore.getState>>)
}

describe('审批决定的返回值契约 (store.workforce.decide)', () => {
  beforeEach(() => {
    decideApprovalMock.mockReset()
    loadApprovalsMock.mockClear()
    loadTasksMock.mockClear()
    selectTaskMock.mockClear()
    seedState()
  })

  it('后端 200 + status=expired (A4 原样返回) 时, decide 返回该行且状态可见', async () => {
    decideApprovalMock.mockResolvedValue({
      id: 2,
      task_id: 't1',
      action_id: 7,
      requested_by: 'admin',
      status: 'expired',
      decided_by: null,
      decision_note: '',
      decided_at: null,
      expires_at: '2026-10-10T00:00:00Z',
      created_at: '2026-10-07T00:00:00Z',
    })
    const row = await useWorkforceStore.getState().decide(2, true)
    expect(row.status).toBe('expired')
    // 组件据此弹"已过期"而不是"已批准" —— 列表刷新仍然发生
    expect(loadApprovalsMock).toHaveBeenCalled()
  })

  it('后端 403 (自审批拦截) 时, decide 必须抛出 —— 不许吞成成功', async () => {
    decideApprovalMock.mockRejectedValue(new Error('自审批被拒: 发起人与审批人同为 admin'))
    await expect(useWorkforceStore.getState().decide(9, true)).rejects.toThrow('自审批被拒')
    // 失败也要把错误落进 store, 供页面横幅展示
    // ⭐ 批次 8-T: 动作类失败的落点是 actionError (错误分域)
    expect(useWorkforceStore.getState().actionError).toContain('自审批被拒')
    // 失败时刷新列表无害但不必发生 —— 关键是不装作成功
    expect(useWorkforceStore.getState().deciding).toBeNull()
  })

  it('批准成功时返回定案行 (approved) 并刷新审批与任务列表', async () => {
    decideApprovalMock.mockResolvedValue({
      id: 6,
      task_id: 't6',
      action_id: 21,
      requested_by: 'demo_seed',
      status: 'approved',
      decided_by: 'user_admin_seed',
      decision_note: '',
      decided_at: '2026-10-27T00:00:00Z',
      expires_at: null,
      created_at: '2026-10-23T00:00:00Z',
    })
    const row = await useWorkforceStore.getState().decide(6, true)
    expect(row.status).toBe('approved')
    expect(loadApprovalsMock).toHaveBeenCalled()
    expect(loadTasksMock).toHaveBeenCalled()
  })
})
