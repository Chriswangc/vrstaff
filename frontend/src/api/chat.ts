/**
 * api/chat.ts — 对话 + 反馈 API
 * 改用 api/client.ts 的 request() — 自动加 Authorization header + 401 自动 refresh.
 * SSE chat 调用在 stores/chat.ts 用 fetchStream 走 query token.
 */

import { request } from './client'

/** 获取对话列表 */
export async function getConversations() {
  return request<{ conversations: any[] }>('/conversations')
}

/** 新建对话 */
export async function createConversation(title?: string) {
  return request<{ id: string; title: string; created_at: string }>('/conversations', {
    method: 'POST',
    body: JSON.stringify({ title: title || '新对话' }),
  })
}

/** 获取对话详情 */
export async function getConversation(id: string) {
  return request<any>(`/conversations/${id}`)
}

/** 删除对话 */
export async function deleteConversation(id: string) {
  return request<{ deleted: boolean }>(`/conversations/${id}`, {
    method: 'DELETE',
  })
}

/** 重命名对话 */
export async function renameConversation(id: string, title: string) {
  return request<{ ok: boolean; id: string; title: string }>(`/conversations/${id}/title`, {
    method: 'PUT',
    body: JSON.stringify({ title }),
  })
}

/** 提交反馈 */
export async function submitFeedback(
  messageId: string,
  rating: 'up' | 'down',
  comment?: string,
) {
  return request<{ received: boolean }>('/feedback', {
    method: 'POST',
    body: JSON.stringify({ message_id: messageId, rating, comment }),
  })
}
