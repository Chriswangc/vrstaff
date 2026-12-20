/** 统一经营看板与 CRM 图谱同步 API。 */
import { request } from './client'
export interface BusinessOverview { perspective: string; metrics: Record<string, number>; recent_activities: Array<{ id: string; subject: string; type: string }>; perspective_narrowed: boolean }
export async function getBusinessOverview(perspective = 'all') { return request<BusinessOverview>(`/business-overview?perspective=${perspective}`) }
export async function graphStatus() { return request<{ counts: Record<string, number>; items: Array<{ id: number; aggregate_type: string; status: string; last_error?: string }> }>('/admin/graph/status') }
export async function graphRetry() { return request<{ processed: number; failed: number }>('/admin/graph/retry', { method: 'POST' }) }
export async function graphRebuild() { return request<{ synced: number }>('/admin/graph/rebuild', { method: 'POST' }) }
export async function graphReconcile() { return request<{ consistent: boolean; postgres: Record<string, number>; neo4j: Record<string, number> }>('/admin/graph/reconcile', { method: 'POST' }) }
export async function queryCrmGraph(center: string) { return request<{ nodes: Array<{ id: string; name: string; labels: string[] }> }>(`/graph/crm?center=${encodeURIComponent(center)}&depth=1`) }
