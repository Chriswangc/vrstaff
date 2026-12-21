/** M09 工作台：视角随请求发送，面板失败显示错误态而不是 0。 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { MemoryRouter } from 'react-router-dom'

const api = vi.hoisted(() => ({ getWorkspace: vi.fn() }))
vi.mock('../src/api/workspace', () => api)

import WorkspacePage from '../src/components/pages/WorkspacePage'

function payload(over: Record<string, unknown> = {}) {
  return {
    perspective: 'all',
    generated_at: '2026-12-21T00:00:00Z',
    kpis: {
      equipment_total: 12,
      active_alarms: 3,
      open_work_orders: 2,
      active_tasks: 4,
      pending_approvals: 1,
    },
    equipment: { total: 12, by_state: { running: 10, fault: 2 }, active_alarms: 3, open_work_orders: 2 },
    tasks: { total: 4, active: 4, by_status: { EXECUTING: 4 }, recent: [] },
    approvals: { pending: 1, recent: [] },
    sources: {
      equipment: { status: 'ok' },
      tasks: { status: 'ok' },
      approvals: { status: 'ok' },
      crm: { status: 'ok' },
    },
    crm_ready: false,
    ...over,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getWorkspace.mockResolvedValue(payload())
})

afterEach(() => cleanup())

describe('WorkspacePage', () => {
  it('首屏以 all 视角请求并渲染 KPI 与四个面板', async () => {
    render(<MemoryRouter><AntApp><WorkspacePage /></AntApp></MemoryRouter>)
    await waitFor(() => expect(api.getWorkspace).toHaveBeenCalledWith('all'))
    expect(await screen.findByTestId('workspace-kpis')).toBeTruthy()
    expect(screen.getByTestId('workspace-equipment-panel')).toBeTruthy()
    expect(screen.getByTestId('workspace-trend-panel')).toBeTruthy()
    expect(screen.getByTestId('workspace-approvals-panel')).toBeTruthy()
    expect(screen.getByTestId('workspace-activity-panel')).toBeTruthy()
  })

  it('切换视角会把 self 发给后端', async () => {
    api.getWorkspace.mockResolvedValue(payload({ perspective: 'self' }))
    render(<MemoryRouter><AntApp><WorkspacePage /></AntApp></MemoryRouter>)
    await screen.findByTestId('workspace-kpis')
    fireEvent.click(screen.getByText('本人'))
    await waitFor(() => expect(api.getWorkspace).toHaveBeenLastCalledWith('self'))
  })

  it('设备源失败时对应面积显示错误，不把失败写成 0', async () => {
    api.getWorkspace.mockResolvedValue(payload({
      kpis: { equipment_total: null, active_alarms: null, open_work_orders: null, active_tasks: 4, pending_approvals: 1 },
      equipment: {},
      sources: {
        equipment: { status: 'error', error: '设备库不可用' },
        tasks: { status: 'ok' },
        approvals: { status: 'ok' },
        crm: { status: 'ok' },
      },
    }))
    render(<MemoryRouter><AntApp><WorkspacePage /></AntApp></MemoryRouter>)
    expect(await screen.findByText('设备库不可用')).toBeTruthy()
    expect(screen.getByTestId('workspace-equipment-panel').textContent).toContain('这份数据取不到')
  })

  // ⭐ 2026-12-21 评审修复: CRM 聚合失败时漏斗显示错误态, 不把「取不到」演成「暂无商机数据」。
  it('CRM 源失败时漏斗面板显示错误态而不是空态', async () => {
    api.getWorkspace.mockResolvedValue(payload({
      crm: {},
      sources: {
        equipment: { status: 'ok' },
        tasks: { status: 'ok' },
        approvals: { status: 'ok' },
        crm: { status: 'error', error: 'CRM 聚合失败' },
      },
    }))
    render(<MemoryRouter><AntApp><WorkspacePage /></AntApp></MemoryRouter>)
    expect(await screen.findByTestId('workspace-funnel-panel')).toBeTruthy()
    const funnel = screen.getByTestId('workspace-funnel-panel').textContent || ''
    expect(funnel).toContain('这份数据取不到')
    expect(funnel).not.toContain('暂无商机数据')
  })

  it('展示 CRM KPI、最近跟进与商机漏斗', async () => {
    api.getWorkspace.mockResolvedValue(payload({ crm: {
      metrics: { customers: 4, leads_pending: 3, opportunity_amount: 120000, won_amount: 320000 },
      recent_activities: [{ id: 'a1', subject: '客户回访', type: 'call' }],
      funnel: { PROPOSAL: { count: 2, amount: 20000 } },
    } }))
    render(<MemoryRouter><AntApp><WorkspacePage /></AntApp></MemoryRouter>)
    expect(await screen.findByTestId('workspace-crm-kpis')).toBeTruthy()
    expect(screen.getByTestId('workspace-funnel-panel').textContent).toContain('PROPOSAL · 2')
    expect(screen.getByTestId('workspace-activity-panel').textContent).toContain('客户回访')
  })
})
