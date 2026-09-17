/**
 * api/weknora.ts — WeKnora 外部知识库 API (走 client.ts → 自动 Authorization + 401 refresh)
 */
import { request } from './client'

export interface WeknoraStatus {
  enabled: boolean
  available: boolean
  base_url: string
  kb_count: number | null
  error?: string
}

export interface WeknoraKB {
  id: string
  name: string
  description: string
  knowledge_count: number
}

export interface WeknoraSearchResult {
  source: 'weknora'
  content: string
  knowledge_filename: string
  knowledge_description: string
  score: number
}

/** GET /api/weknora/status */
export function getWeknoraStatus(): Promise<WeknoraStatus> {
  return request<WeknoraStatus>('/weknora/status')
}

/** GET /api/weknora/knowledge-bases */
export function listKnowledgeBases(): Promise<{
  kb_count: number
  kbs: WeknoraKB[]
  error?: string
}> {
  return request('/weknora/knowledge-bases')
}

/** GET /api/weknora/search?query=... */
export async function searchWeknora(
  query: string,
  kbIds?: string[],
): Promise<WeknoraSearchResult[]> {
  const params = new URLSearchParams({ query })
  if (kbIds && kbIds.length > 0) params.set('kb_ids', kbIds.join(','))
  try {
    return await request<WeknoraSearchResult[]>(
      `/weknora/search?${params.toString()}`,
    )
  } catch (e) {
    // 后端暂未实现 search 端点 → 返回空数组 + 静默
    console.warn('[weknora] search 端点未实现:', e)
    return []
  }
}
