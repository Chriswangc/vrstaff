/**
 * api/extensions.ts — 扩展源管理 API
 * 对应后端 backend/app/api/extensions.py
 */

import { request } from './client'

export interface ExtensionItem {
  id: string
  name: string
  description: string
  type: 'mcp' | 'api' | 'weknora'
  config: Record<string, any>
  enabled: boolean
  status: string
  created_at: string
  updated_at: string
}

export async function listExtensions() {
  return request<{ extensions: ExtensionItem[] }>('/extensions')
}
export async function createExtension(data: {
  name: string
  description?: string
  type: 'mcp' | 'api'
  config: Record<string, any>
  enabled?: boolean
}) {
  return request<{ id: string; ok: boolean }>('/extensions', {
    method: 'POST',
    body: JSON.stringify(data),
  })
}
export async function updateExtension(id: string, patch: Partial<{
  name: string
  description: string
  config: Record<string, any>
  enabled: boolean
}>) {
  return request<{ ok: boolean; updated: string[] }>(`/extensions/${id}`, {
    method: 'PUT',
    body: JSON.stringify(patch),
  })
}
export async function deleteExtension(id: string) {
  return request<{ deleted: boolean; id: string }>(`/extensions/${id}`, {
    method: 'DELETE',
  })
}
export async function testExtension(id: string, query = 'test query') {
  return request<{ ok: boolean; result_count?: number; results?: any[]; error?: string }>(
    `/extensions/${id}/test`,
    { method: 'POST', body: JSON.stringify({ query }) },
  )
}
export async function getExtensionsStatus() {
  return request<{ total: number; enabled: number; active: number; by_type: Record<string, number> }>(
    '/extensions/status',
  )
}
