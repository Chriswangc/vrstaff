/** M14：财务详情抽屉、修订历史、合同设备清单和回款。 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

const api = vi.hoisted(() => ({
  listFinance: vi.fn(), createFinance: vi.fn(), deleteFinance: vi.fn(), submitFinance: vi.fn(),
  listFinanceRevisions: vi.fn(), listContractItems: vi.fn(), addContractItem: vi.fn(), removeContractItem: vi.fn(),
}))
vi.mock('../src/api/finance', () => api)

import { ContractsPage } from '../src/components/pages/FinancePages'

beforeEach(() => {
  vi.clearAllMocks()
  api.listFinance.mockImplementation(async (kind: string) => ({ items: kind === 'contracts' ? [{ id: 'c1', contract_no: 'CT-1', title: '年度合同', amount: 100, status: 'draft' }] : [{ id: 'p1', contract_id: 'c1', amount: 20, status: 'posted' }], total: 1 }))
  api.listFinanceRevisions.mockResolvedValue({ items: [{ id: 1, revision: 1, created_at: '2026-12-21', snapshot: { title: '旧版合同' } }] })
  api.listContractItems.mockResolvedValue({ items: [{ id: 'i1', asset_no: 'EQ-0001', description: '主泵' }] })
})
afterEach(() => cleanup())

describe('FinancePage', () => {
  it('合同详情抽屉展示概览/修订历史/设备清单/回款', async () => {
    render(<AntApp><ContractsPage /></AntApp>)
    fireEvent.click(await screen.findByRole('button', { name: /详\s*情/ }))
    expect(await screen.findByTestId('finance-detail-drawer')).toBeTruthy()
    for (const label of ['概览', '修订历史', '设备清单', '回款']) expect(screen.getByRole('tab', { name: label })).toBeTruthy()
    await waitFor(() => expect(api.listFinanceRevisions).toHaveBeenCalledWith('contracts', 'c1'))
    await waitFor(() => expect(api.listContractItems).toHaveBeenCalledWith('c1'))
    fireEvent.click(screen.getByRole('tab', { name: '修订历史' }))
    expect(await screen.findByText(/旧版合同/)).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: '设备清单' }))
    expect(await screen.findByText(/EQ-0001/)).toBeTruthy()
  })
})
