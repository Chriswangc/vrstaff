/**
 * api/documents.ts — 文档导入 API
 *
 * ⭐ 全部经 client.ts 的 requestRaw/request 语义 (自动 Authorization + 401
 *   refresh + 统一未授权翻译)。2026-10-27 走查实测: 本文件曾经裸 fetch +
 *   getAccessToken(), token 过期时把后端英文 detail ("Invalid or expired
 *   token") 原样弹给用户 —— 二进制/FormData 响应也必须走统一 401 层。
 */

import { requestRaw } from './client'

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

// ⚠️ requestRaw/request 会自动加 /api 前缀 —— 这里只给 /api 之后的部分。
//   曾经写成 '/api/documents' → 实际请求 /api/api/documents → 404
//   (2026-10-27 回归抓到: 大盘用例的"失败请求"监视器看到 404)。
const BASE_URL = '/documents'

/** 把非 2xx 的后端 detail 翻译成带中文兜底的异常 (401 已由 client 层统一处理) */
async function ensureOk(res: Response, fallback: string): Promise<Response> {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '' }))
    throw new Error(err.detail || fallback)
  }
  return res
}

/** 上传 + 导入文档 (multipart; Content-Type 由浏览器按 FormData 自动生成) */
export async function uploadDocument(file: File): Promise<IngestResult> {
  const formData = new FormData()
  formData.append('file', file)
  const res = await requestRaw(`${BASE_URL}/upload`, {
    method: 'POST',
    body: formData,
  })
  return ensureOk(res, '上传失败').then((r) => r.json())
}

/** 获取文档列表 */
export async function getDocuments(): Promise<{ documents: ImportedDocument[] }> {
  const res = await requestRaw(BASE_URL)
  return ensureOk(res, '请求失败').then((r) => r.json())
}

/** 删除文档 */
export async function deleteDocument(id: string) {
  const res = await requestRaw(`${BASE_URL}/${id}`, { method: 'DELETE' })
  return ensureOk(res, '删除失败').then((r) => r.json())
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
  const res = await requestRaw(`${BASE_URL}/${docId}/permissions`, {
    method: 'PUT',
    body: JSON.stringify(patch),
  })
  return ensureOk(res, '权限更新失败').then((r) => r.json())
}

// ============================================================
// 文档预览 (原文件 / 转换内容)
// ============================================================

/** 取原始文件字节 (PDF 走这里, 交给浏览器原生查看器) */
export async function fetchDocumentFile(docId: string): Promise<Blob> {
  const res = await requestRaw(`${BASE_URL}/${docId}/file`)
  return ensureOk(res, '读取原文件失败').then((r) => r.blob())
}

/** 取预览内容 (markdown/text 原文, docx 转好的 HTML) */
export async function fetchDocumentPreview(docId: string): Promise<string> {
  const res = await requestRaw(`${BASE_URL}/${docId}/preview`)
  return ensureOk(res, '预览失败').then((r) => r.text())
}
