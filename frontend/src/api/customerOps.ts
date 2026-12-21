/** 客户运营三资源 API。 */
import { request } from './client'
export interface OpsRecord { id: string; [key: string]: unknown }
export async function listOps(path: 'service/tickets' | 'deliveries' | 'customer-success', page = 1) {
  // ⭐ 2026-12-21 评审修复: 列表页接分页参数 (之前恒拿第 1 页, 超 20 条不可见)。
  return request<{ items: OpsRecord[]; total: number }>(`/${path}?page=${page}&page_size=20`)
}
export async function createOps(path: 'service/tickets' | 'deliveries' | 'customer-success', data: Record<string, unknown>) {
  return request<OpsRecord>(`/${path}`, { method: 'POST', body: JSON.stringify(data) })
}
export async function ticketToWorkOrder(id: string) { return request(`/service/tickets/${encodeURIComponent(id)}/work-order`, { method: 'POST' }) }
