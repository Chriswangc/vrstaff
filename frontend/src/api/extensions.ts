/**
 * api/extensions.ts — 拓展（领域 server）只读清单 API
 * 对应后端 backend/app/api/extensions.py
 *
 * ⭐ 切片 2 · 2d（规约决策 49 / 65 / 80）：拓展管理**只读**。
 *   · 列表 = **包里声明的 server**（不是数据库）；
 *   · 新建 / 修改 / 删除三个接口**已下线** ⇒ 这里不再有对应函数；
 *   · 探活（POST /{id}/test）**保留** —— 它是唯一还在的动作。
 *   ⇒ 「要改绑定，改清单一行再重启」—— 页面不再是配置入口。
 */

import { request } from './client'

/**
 * 拓展状态词汇 —— 与后端 `app/api/extensions.py` 的 STATUS_* 一一对应。
 *
 * ⚠️ 这里是**唯一**的前端真相源: 组件不许自己写 'active' → '运行中' 的
 *   映射表, 否则后端加一档状态就得改两处, 漏一处就显示成"错误"。
 *
 * ⚠️ 'unknown' 这一档最要紧: 没探过活就**不能说它好**。
 *   过去后端把 status 写死成 'active', 于是每个源都显示「运行中」——
 *   包括服务根本连不上的那种(实测 health_check()=False)。
 *
 * ⭐ 写接口下线后**没有启停开关** ⇒ 不再有 'inactive'（用户停用）这一档:
 *   多一档就多一种"界面渲染出一个没人能产生的状态"的可能。
 */
export const EXTENSION_STATUS = {
  /** 探活通过(真的可达) */
  active: 'active',
  /** 包里声明了，但配置不成立(如脚本不存在) */
  unavailable: 'unavailable',
  /** 探活失败 */
  error: 'error',
  /** 从未探过活 —— 界面必须显示「未检测」, 不能显示「运行中」 */
  unknown: 'unknown',
} as const

export type ExtensionStatus = (typeof EXTENSION_STATUS)[keyof typeof EXTENSION_STATUS]

/** 风险档（server 级，与后端 ActionBus 读的是同一份） */
export type ExtensionRisk = 'READ' | 'WRITE' | 'EXTERNAL' | 'DESTRUCTIVE'

export interface ExtensionItem {
  id: string
  name: string
  description: string
  type: 'mcp'
  /** 内置 server（工作区 / shell）由内核发布，不由包携带 */
  builtin: boolean
  /** 风险档（server 级） */
  risk: ExtensionRisk | string
  /** ⭐ 绑定了它的岗位 id 列表（来自包的 employees[].tools） */
  bound_roles: string[]
  /** 传输配置（无管理权限时后端会置空并标 config_redacted） */
  config: Record<string, any>
  /** 无管理权限时为 true（config 被隐藏） */
  config_redacted?: boolean
  /** 后端算好的对外状态(见 EXTENSION_STATUS) */
  status: ExtensionStatus | string
  /** 状态的一句话说明(给 tooltip) */
  status_detail?: string | null
  /** 上次探活时间; null = 从没探过 */
  probed_at?: string | null
}

export async function listExtensions() {
  return request<{ extensions: ExtensionItem[] }>('/extensions')
}

/**
 * 「检测」的结果。
 *
 * ⚠️ 语义(2026-10-20 定的, 切片 2 · 2d 沿用): 只做**探活**
 *   (只读 tools/list, 不发副作用) ⇒ 结论是"可达 + 发现了哪些工具",
 *   而不是"返回 N 条结果"。硬套检索口径就是另一句谎话。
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
}

export async function testExtension(id: string) {
  return request<ExtensionTestResult>(`/extensions/${id}/test`, { method: 'POST' })
}

export async function getExtensionsStatus() {
  return request<{
    total: number
    active: number
    by_status?: Record<string, number>
    by_risk?: Record<string, number>
  }>(
    '/extensions/status',
  )
}
