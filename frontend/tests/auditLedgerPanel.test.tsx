/**
 * ============================================================
 * auditLedgerPanel.test.tsx — 审计与观测 · 动作账本 / 复核事件 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. 动作账本渲染 (任务 / server:tool / 结局 / 风险档);
 *   2. 账本取不到 → FetchNotice(error) (不是"还没有记录");
 *   3. 复核事件渲染 (verdict / expected / actual);
 *   4. 复核取不到 → FetchNotice(error)。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import {
  ActionsLedgerPanel,
  VerificationsPanel,
} from '../src/components/AuditLedgerPanel'

const opsApi = vi.hoisted(() => ({
  listAuditActions: vi.fn(),
  listAuditVerifications: vi.fn(),
}))

vi.mock('../src/api/operations', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return {
    ...actual,
    listAuditActions: opsApi.listAuditActions,
    listAuditVerifications: opsApi.listAuditVerifications,
  }
})

beforeEach(() => {
  opsApi.listAuditActions.mockReset()
  opsApi.listAuditVerifications.mockReset()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('ActionsLedgerPanel · 全局动作账本', () => {
  it('渲染动作行 (任务 / server:tool / 结局)', async () => {
    opsApi.listAuditActions.mockResolvedValue({
      actions: [
        {
          id: 1,
          task_id: 't-9001',
          step_index: 0,
          server_id: 'equipment',
          tool_name: 'start_pump',
          args_json: '{"asset_no":"EQ-0001"}',
          risk_level: 'WRITE',
          status: 'EXECUTED',
          idempotency_key: 'k1',
          result_json: '{}',
          error: null,
          approved_by: null,
          approved_at: null,
          created_at: '2026-12-16T08:00:00Z',
          executed_at: '2026-12-16T08:00:01Z',
        },
      ],
      total: 1,
    })
    render(<ActionsLedgerPanel />)
    expect(await screen.findByText('equipment:start_pump')).toBeTruthy()
    expect(screen.getByText('t-9001')).toBeTruthy()
    expect(screen.getByText('EXECUTED')).toBeTruthy()
    expect(screen.getByText('WRITE')).toBeTruthy()
  })

  it('账本取不到 → FetchNotice(error), 不冒充空账本', async () => {
    opsApi.listAuditActions.mockRejectedValue(new Error('账本不可达'))
    render(<ActionsLedgerPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('账本不可达')
  })
})

describe('VerificationsPanel · 执行后复核事件', () => {
  it('渲染复核行 (verdict / task / action)', async () => {
    opsApi.listAuditVerifications.mockResolvedValue({
      verifications: [
        {
          id: 7,
          task_id: 't-9001',
          action_id: '1',
          expected: { state: 'running' },
          actual: { state: 'running' },
          verdict: 'ok',
          at: '2026-12-16T08:00:05Z',
        },
      ],
      total: 1,
    })
    render(<VerificationsPanel />)
    expect(await screen.findByText('ok')).toBeTruthy()
    expect(screen.getByText('t-9001')).toBeTruthy()
    expect(screen.getAllByText(/running/).length).toBeGreaterThan(0)
  })

  it('复核取不到 → FetchNotice(error)', async () => {
    opsApi.listAuditVerifications.mockRejectedValue(new Error('复核表不可达'))
    render(<VerificationsPanel />)
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('复核表不可达')
  })
})
