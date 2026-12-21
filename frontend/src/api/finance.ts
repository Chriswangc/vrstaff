/** 报价 / 合同 / 回款 API。 */
import { request } from './client'
export interface FinanceRecord { id: string; [key: string]: unknown }
export async function listFinance(
  kind: 'quotes' | 'contracts' | 'payments',
  page = 1,
  options: { contractId?: string; pageSize?: number } = {},
) {
  const params = new URLSearchParams({ page: String(page), page_size: String(options.pageSize ?? 20) })
  // ⭐ 2026-12-21 评审修复: 合同详情按 contract_id 在后端筛回款, 不再拿全局首页在前端硬筛。
  if (options.contractId) params.set('contract_id', options.contractId)
  return request<{ items: FinanceRecord[]; total: number }>(`/finance/${kind}?${params}`)
}
export async function createFinance(kind: 'quotes' | 'contracts' | 'payments', data: Record<string, unknown>) {
  return request<FinanceRecord>(`/finance/${kind}`, { method: 'POST', body: JSON.stringify(data) })
}
export async function updateFinance(kind: 'quotes' | 'contracts', id: string, data: Record<string, unknown>) {
  return request<FinanceRecord>(`/finance/${kind}/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(data) })
}
export async function deleteFinance(kind: 'quotes' | 'contracts' | 'payments', id: string) {
  return request(`/finance/${kind}/${encodeURIComponent(id)}`, { method: 'DELETE' })
}
export async function submitFinance(kind: 'quotes' | 'contracts', id: string) {
  return request<{ approval_id: string }>(`/finance/${kind}/${encodeURIComponent(id)}/submit`, { method: 'POST' })
}
export async function listContractItems(id: string) {
  return request<{ items: Array<{ id: string; asset_no: string; description: string }> }>(`/finance/contracts/${encodeURIComponent(id)}/items`)
}
export async function addContractItem(id: string, assetNo: string) {
  return request(`/finance/contracts/${encodeURIComponent(id)}/items`, { method: 'POST', body: JSON.stringify({ asset_no: assetNo }) })
}
export async function removeContractItem(contractId: string, itemId: string) {
  return request(`/finance/contracts/${encodeURIComponent(contractId)}/items/${encodeURIComponent(itemId)}`, { method: 'DELETE' })
}
export async function listFinanceRevisions(kind: 'quotes' | 'contracts', id: string) {
  return request<{ items: Array<{ id: number; revision: number; snapshot: Record<string, unknown>; created_by: string; created_at: string }> }>(`/finance/${kind}/${encodeURIComponent(id)}/revisions`)
}
