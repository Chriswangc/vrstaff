/**
 * api/documents.ts — 文档导入 API 封装
 */

const BASE_URL = '/api/documents'

export interface ImportedDocument {
  id: string
  name: string
  type: string
  size: number
  chunk_count: number
  entity_count: number
  relation_count: number
  status: 'ok' | 'partial'
  created_at: string
}

export interface IngestResult {
  doc_id: string
  name: string
  type: string
  chunk_count: number
  entity_count: number
  relation_count: number
  status: 'ok' | 'partial'
}

async function handle(res: Response) {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `请求失败 (${res.status})`)
  }
  return res.json()
}

/** 上传并导入文档（同步完成，耗时含 LLM 抽取） */
export async function uploadDocument(file: File): Promise<IngestResult> {
  const formData = new FormData()
  formData.append('file', file)
  return handle(await fetch(`${BASE_URL}/upload`, { method: 'POST', body: formData }))
}

/** 获取文档列表 */
export async function getDocuments(): Promise<{ documents: ImportedDocument[] }> {
  return handle(await fetch(BASE_URL))
}

/** 删除文档（清理 ChromaDB + Neo4j + SQLite + BM25） */
export async function deleteDocument(id: string) {
  return handle(await fetch(`${BASE_URL}/${id}`, { method: 'DELETE' }))
}