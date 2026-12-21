/** CRM AI 与审计日志 API。 */
import { request } from './client'
export interface InsightResponse { summary: string; evidence: string[] }
export async function generateInsight(subjectType: string, id: string) { return request<InsightResponse>(`/crm/insights/${encodeURIComponent(subjectType)}/${encodeURIComponent(id)}`, { method: 'POST' }) }
// ⭐ 2026-12-21 评审修复: 后端字段是 subject_type / subject_id (之前发 subject, 被 Pydantic 静默忽略)。
export async function askIntelligence(question: string, subjectType?: string, subjectId?: string) { return request<InsightResponse>('/intelligence/ask', { method: 'POST', body: JSON.stringify({ question, subject_type: subjectType, subject_id: subjectId }) }) }
export interface AuditLogRow { id: number; action: string; actor_user_id: string; resource_type: string; resource_id: string; result: string; summary: string; created_at: string }
export async function listAuditLogs(params: { keyword?: string; page?: number } = {}) { const q = new URLSearchParams(); if (params.keyword) q.set('keyword', params.keyword); if (params.page) q.set('page', String(params.page)); return request<{ items: AuditLogRow[]; total: number }>(`/admin/audit-logs${q.size ? `?${q}` : ''}`) }
