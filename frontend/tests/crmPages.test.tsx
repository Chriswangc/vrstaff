/** M11：客户详情六页签 + 商机列表/看板切换。 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

const api = vi.hoisted(() => ({
  listCrm: vi.fn(), createCrm: vi.fn(), updateCrm: vi.fn(), deleteCrm: vi.fn(),
  convertLead: vi.fn(), moveOpportunity: vi.fn(), releaseToPool: vi.fn(), claimFromPool: vi.fn(),
  listCustomerAssets: vi.fn(), attachCustomerAsset: vi.fn(),
}))
vi.mock('../src/api/crm', () => api)

import { CustomersPage, OpportunitiesPage } from '../src/components/pages/CrmPages'

beforeEach(() => {
  vi.clearAllMocks()
  window.history.replaceState({}, '', '/')
  api.listCustomerAssets.mockResolvedValue({ items: [{ asset_no: 'EQ-0001', created_at: '' }] })
})
afterEach(() => cleanup())

describe('CRM 页面', () => {
  it('客户详情抽屉包含概览/跟进/商机/任务/设备/时间线', async () => {
    api.listCrm.mockImplementation(async (resource: string) => ({
      items: resource === 'customers' ? [{ id: 'c1', name: '客户甲', industry: '制造' }] : resource === 'activities' ? [{ id: 'a1', customer_id: 'c1', subject: '首次回访' }] : [],
      total: 1, page: 1, page_size: 100, total_pages: 1,
    }))
    render(<AntApp><CustomersPage /></AntApp>)
    fireEvent.click(await screen.findByRole('button', { name: /详\s*情/ }))
    expect(await screen.findByTestId('customer-detail-drawer')).toBeTruthy()
    for (const label of ['概览', '跟进', '商机', '任务', '设备', '时间线']) expect(screen.getByRole('tab', { name: label })).toBeTruthy()
    await waitFor(() => expect(api.listCustomerAssets).toHaveBeenCalledWith('c1'))
  })

  it('商机页可切到看板并按阶段分栏', async () => {
    api.listCrm.mockResolvedValue({ items: [{ id: 'o1', name: '一号商机', stage: 'PROPOSAL', amount: 1000, currency: 'CNY' }], total: 1, page: 1, page_size: 20, total_pages: 1 })
    render(<AntApp><OpportunitiesPage /></AntApp>)
    await screen.findByText('一号商机')
    fireEvent.click(screen.getByText('看板'))
    expect(await screen.findByTestId('opportunity-kanban')).toBeTruthy()
    expect(screen.getByText(/PROPOSAL · 1/)).toBeTruthy()
  })
})
