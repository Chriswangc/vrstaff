/**
 * ============================================================
 * orchestrationPage.test.tsx — 编排页 (S5: 仅 ActionBus 审计流水 + 任务台)
 * ============================================================
 *
 * 守的性质:
 *   1. 页签只剩 audit / tasks 两个 (工作流页签已退役);
 *   2. initialTab="tasks" → 直接落任务台页签, 说明文案讲的是任务状态机;
 *   3. 切到审计流水 → 走 TaskActions 消费链 (无任务时显示真空态, 不是沉默);
 *   4. 任务列表取不到 → FetchNotice(error) (不显示"还没有任务")。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import OrchestrationPage from '../src/components/pages/OrchestrationPage'
import { useWorkforceStore } from '../src/stores/workforce'

const tasksApi = vi.hoisted(() => ({
  listTasks: vi.fn(),
}))

vi.mock('../src/api/tasks', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, listTasks: tasksApi.listTasks }
})

vi.mock('../src/components/WorkforceView', async () => {
  const React = await import('react')
  return {
    default: () =>
      React.createElement('div', { 'data-testid': 'workforce-view-stub' }, '任务台占位'),
  }
})

beforeEach(() => {
  tasksApi.listTasks.mockReset()
  useWorkforceStore.setState({
    tasks: [],
    tasksTotal: 0,
    tasksActiveTotal: 0,
    tasksScope: null,
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
    loadingTasks: false,
    loadingTaskDetail: false,
    tasksError: null,
    detailError: null,
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('OrchestrationPage · 单模块运维工作台', () => {
  it('initialTab="tasks" → 任务台页签 + 状态机说明 (工作流页签已退役)', () => {
    render(<MemoryRouter><OrchestrationPage initialTab="tasks" /></MemoryRouter>)
    expect(screen.getByTestId('workforce-view-stub')).toBeTruthy()
    expect(screen.getByTestId('orch-description').textContent).toContain('态状态机')
    expect(screen.queryByText('工作流')).toBeNull()
  })

  it('切到 ActionBus 审计流水 → 任务为空时明说「还没有任务」(不是沉默)', async () => {
    tasksApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
    render(<MemoryRouter><OrchestrationPage initialTab="tasks" /></MemoryRouter>)
    fireEvent.click(screen.getByText('ActionBus 审计流水'))
    await waitFor(() => {
      expect(screen.getByTestId('orch-description').textContent).toContain('所有副作用的唯一收口点')
    })
    expect(
      await screen.findByText('还没有任务 —— 在任务台建一个任务, 动作流水会落在这里'),
    ).toBeTruthy()
  })

  it('审计流水任务列表取不到 → FetchNotice(error)', async () => {
    tasksApi.listTasks.mockRejectedValue(new Error('任务列表不可达'))
    render(<MemoryRouter><OrchestrationPage initialTab="audit" /></MemoryRouter>)
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('任务列表不可达')
  })
})
