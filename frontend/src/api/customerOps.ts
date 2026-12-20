/** 客户运营三资源 API。 */
import { request } from './client'
export interface OpsRecord { id: string; [key: string]: unknown }
export async function listOps(path: 'service/tickets' | 'deliveries' | 'customer-success') {
  return request<{ items: OpsRecord[]; total: number }>(`/${path}`)
}
export async function createOps(path: 'service/tickets' | 'deliveries' | 'customer-success', data: Record<string, unknown>) {
  return request<OpsRecord>(`/${path}`, { method: 'POST', body: JSON.stringify(data) })
}
export async function ticketToWorkOrder(id: string) { return request(`/service/tickets/${encodeURIComponent(id)}/work-order`, { method: 'POST' }) }
