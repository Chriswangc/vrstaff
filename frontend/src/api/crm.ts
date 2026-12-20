/** CRM 客户经营主干 API。 */

import { request } from './client'

export type CrmResource = 'customers' | 'leads' | 'contacts' | 'opportunities' | 'activities' | 'tasks'
export interface CrmRecord { id: string; [key: string]: unknown }
export interface CrmPage<T = CrmRecord> {
  items: T[]
  page: number
  page_size: number
  total: number
  total_pages: number
}

export async function listCrm(resource: CrmResource, params: { page?: number; page_size?: number; query?: string; status?: string; include_pool?: boolean } = {}) {
  const q = new URLSearchParams()
  if (params.page) q.set('page', String(params.page))
  if (params.page_size) q.set('page_size', String(params.page_size))
  if (params.query) q.set('query', params.query)
  if (params.status) q.set('status', params.status)
  if (params.include_pool) q.set('include_pool', 'true')
  return request<CrmPage>(`/crm/${resource}${q.size ? `?${q}` : ''}`)
}

export async function createCrm(resource: CrmResource, data: Record<string, unknown>) {
  return request<CrmRecord>(`/crm/${resource}`, { method: 'POST', body: JSON.stringify(data) })
}

export async function updateCrm(resource: CrmResource, id: string, data: Record<string, unknown>) {
  return request<CrmRecord>(`/crm/${resource}/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(data) })
}

export async function deleteCrm(resource: CrmResource, id: string) {
  return request<{ ok: boolean }>(`/crm/${resource}/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export async function convertLead(id: string) {
  return request<{ customer: CrmRecord; opportunity: CrmRecord }>(`/crm/leads/${encodeURIComponent(id)}/convert`, { method: 'POST' })
}

export async function moveOpportunity(id: string, stage: string) {
  return request<CrmRecord>(`/crm/opportunities/${encodeURIComponent(id)}/stage`, { method: 'POST', body: JSON.stringify({ stage }) })
}

export async function releaseToPool(resource: 'customers' | 'leads', id: string, reason: string) {
  return request<CrmRecord>(`/crm/${resource}/${encodeURIComponent(id)}/release`, { method: 'POST', body: JSON.stringify({ reason }) })
}

export async function claimFromPool(resource: 'customers' | 'leads', id: string) {
  return request<CrmRecord>(`/crm/${resource}/${encodeURIComponent(id)}/claim`, { method: 'POST' })
}

export async function listDuplicates() {
  return request<{ groups: Array<{ resource: string; normalized_name: string; count: number; items: Array<{ id: string; name: string }> }> }>('/crm/lifecycle/duplicates')
}

export async function listCustomerAssets(customerId: string) {
  return request<{ items: Array<{ asset_no: string; created_at: string }> }>(`/crm/customers/${encodeURIComponent(customerId)}/assets`)
}

export async function attachCustomerAsset(customerId: string, assetNo: string) {
  return request(`/crm/customers/${encodeURIComponent(customerId)}/assets`, { method: 'POST', body: JSON.stringify({ asset_no: assetNo }) })
}

export async function detachCustomerAsset(customerId: string, assetNo: string) {
  return request(`/crm/customers/${encodeURIComponent(customerId)}/assets/${encodeURIComponent(assetNo)}`, { method: 'DELETE' })
}
