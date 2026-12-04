/**
 * api/extensions.ts — 扩展源管理 API
 * 对应后端 backend/app/api/extensions.py
 */

import { request } from './client'

/**
 * 扩展源的状态词汇 —— 与后端 `app/api/extensions.py` 的 STATUS_* 一一对应。
 *
 * ⚠️ 这里是**唯一**的前端真相源: 组件不许自己写 'active' → '运行中' 的
 *   映射表, 否则后端加一档状态就得改两处, 漏一处就显示成"错误"。
 *
 * ⚠️ 'unknown' 这一档最要紧: 没探过活就**不能说它好**。
 *   过去后端把 status 写死成 'active', 于是每个源都显示「运行中」——
 *   包括 WeKnora 服务根本连不上的那种(实测 health_check()=False)。
 */
export const EXTENSION_STATUS = {
  /** 启用且探活通过(真的可达) */
  active: 'active',
  /** 用户停用了 */
  inactive: 'inactive',
  /** 启用但本部署没开这个能力(如 WEKNORA_ENABLED=false) */
  unavailable: 'unavailable',
  /** 启用但探活失败 */
  error: 'error',
  /** 启用但从未探过活 —— 界面必须显示「未检测」, 不能显示「运行中」 */
  unknown: 'unknown',
} as const

export type ExtensionStatus = (typeof EXTENSION_STATUS)[keyof typeof EXTENSION_STATUS]

export interface ExtensionItem {
  id: string
  name: string
  description: string
  type: 'mcp' | 'api' | 'weknora'
  config: Record<string, any>
  enabled: boolean
  /** 后端算好的对外状态(见 EXTENSION_STATUS) */
  status: ExtensionStatus | string
  /** 状态的一句话说明(给 tooltip) */
  status_detail?: string | null
  /** 上次探活时间; null = 从没探过 */
  probed_at?: string | null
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
/**
 * 「测试」的结果。
 *
 * ⚠️ 语义变了(2026-10-20): 以前这个接口只做"发个 query 试试", 于是
 *   内置 demo MCP server(只有 submit_reimbursement 这类业务工具, 没有
 *   search 工具)一律报失败, 而用户看到的是"这个 server 坏了"。
 *   现在后端先**探活**(只读 tools/list, 不发副作用), 再按类型决定要不要
 *   真检索一次, 并把结论写回 status —— 所以这里多了 status/detail/tools。
 */
export interface ExtensionTestResult {
  id?: string
  ok: boolean
  /** 探活结论(与状态列同一个词) */
  status?: ExtensionStatus | string
  /** 人话说明(可达/不可达/发现了哪些工具) */
  detail?: string
  /** MCP server 提供的工具名(探活时发现的) */
  tools?: string[]
  error?: string | null
  result_count?: number | null
  results?: any[]
}

export async function testExtension(id: string, query = 'test query') {
  return request<ExtensionTestResult>(
    `/extensions/${id}/test`,
    { method: 'POST', body: JSON.stringify({ query }) },
  )
}
export async function getExtensionsStatus() {
  return request<{
    total: number
    enabled: number
    active: number
    by_status?: Record<string, number>
    by_type: Record<string, number>
  }>(
    '/extensions/status',
  )
}
