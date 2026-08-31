/**
 * ================================================================
 * chat.ts — 前端 API 调用封装
 * ================================================================
 * 
 * 封装与后端 API 的通信，统一错误处理
 * 被 stores/conversation.ts 使用
 */

const BASE_URL = '/api'

/** 统一请求封装 */
async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE_URL}${url}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!response.ok) {
    const err = await response.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || err.error?.message || `请求失败 (${response.status})`)
  }
  return response.json()
}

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

/** 提交反馈 */
export async function submitFeedback(messageId: string, rating: 'up' | 'down', comment?: string) {
  return request<{ received: boolean }>('/feedback', {
    method: 'POST',
    body: JSON.stringify({ message_id: messageId, rating, comment }),
  })
}