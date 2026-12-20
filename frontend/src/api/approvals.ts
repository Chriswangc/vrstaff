/** 通用业务审批 API。 */
import { request } from './client'
export interface BusinessApproval { id: string; subject_type: string; subject_id: string; title: string; status: string; applicant_user_id: string; required_permission: string; decision_note?: string | null; created_at: string; actions?: Array<{ id: number; action: string; actor_user_id: string; created_at: string }> }
export async function listBusinessApprovals(kind: 'inbox' | 'initiated' | 'processed') {
  return request<{ items: BusinessApproval[]; total: number }>(`/approvals/business?kind=${kind}`)
}
export async function getBusinessApproval(id: string) { return request<BusinessApproval>(`/approvals/business/${encodeURIComponent(id)}`) }
export async function decideBusinessApproval(id: string, approve: boolean, note = '') {
  return request<BusinessApproval>(`/approvals/business/${encodeURIComponent(id)}/decide`, { method: 'POST', body: JSON.stringify({ approve, note }) })
}
export async function withdrawBusinessApproval(id: string) { return request<BusinessApproval>(`/approvals/business/${encodeURIComponent(id)}/withdraw`, { method: 'POST' }) }
