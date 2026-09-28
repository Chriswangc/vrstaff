/**
 * api/documents.ts — 文档导入 API (走 client.ts → 自动 Authorization + 401 refresh)
 */

import { getAccessToken } from './client'

export interface ImportedDocument {
  id: string
  name: string
  type: string
  size: number
  chunk_count: number
  entity_count: number
  relation_count: number
  status: 'processing' | 'ok' | 'partial' | 'error'
  progress: number
  stage: string
  error_msg?: string
  created_at: string
  // 权限元数据 (SPEC 2.1 — 后端 documents 表已含这些列)
  author_id?: string | null
  team_id?: string
  is_public?: 0 | 1
  doc_status?: 'draft' | 'published' | 'archived'
  read_deny_user?: string
  security_level?: 'public' | 'internal' | 'confidential'
}

export interface IngestResult {
  doc_id: string
  name: string
  status: string
}

const BASE_URL = '/api/documents'

/** 上传 + 导入文档 (multipart, 需手动加 Authorization, 因为 FormData 不能用 JSON 头) */
export async function uploadDocument(file: File): Promise<IngestResult> {
  const formData = new FormData()
  formData.append('file', file)
  const token = getAccessToken()
  const res = await fetch(`${BASE_URL}/upload`, {
    method: 'POST',
    body: formData,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `上传失败 (${res.status})`)
  }
  return res.json()
}

/** 获取文档列表 */
export async function getDocuments(): Promise<{ documents: ImportedDocument[] }> {
  const token = getAccessToken()
  const res = await fetch(BASE_URL, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `请求失败 (${res.status})`)
  }
  return res.json()
}

/** 删除文档 */
export async function deleteDocument(id: string) {
  const token = getAccessToken()
  const res = await fetch(`${BASE_URL}/${id}`, {
    method: 'DELETE',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `删除失败 (${res.status})`)
  }
  return res.json()
}

/** 修改文档权限字段 (PUT /api/documents/{id}/permissions) */
export async function updateDocumentPermissions(
  docId: string,
  patch: {
    is_public?: boolean
    security_level?: 'public' | 'internal' | 'confidential'
    doc_status?: 'draft' | 'published' | 'archived'
    read_deny_user?: string[]
    team_id?: string
  },
) {
  const token = getAccessToken()
  const res = await fetch(`${BASE_URL}/${docId}/permissions`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(patch),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `权限更新失败 (${res.status})`)
  }
  return res.json()
}
