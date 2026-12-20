/** 当前用户站内消息 API。 */
import { request } from './client'
export interface NotificationItem { id: string; type: string; title: string; body: string; link?: string | null; read_at?: string | null; created_at: string }
export async function listNotifications(unreadOnly = false) { return request<{ items: NotificationItem[]; total: number }>(`/notifications?unread_only=${unreadOnly}`) }
export async function unreadNotificationCount() { return request<{ unread: number }>('/notifications/unread-count') }
export async function markNotificationRead(id: string) { return request(`/notifications/${encodeURIComponent(id)}/read`, { method: 'POST' }) }
export async function markAllNotificationsRead() { return request('/notifications/read-all', { method: 'POST' }) }
