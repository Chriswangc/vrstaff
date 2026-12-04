/**
 * ============================================================
 * api.ts — 浏览器级用例的"后端真相"通道（跨 spec 复用）
 * ============================================================
 *
 * 为什么需要它:
 *   本项目的浏览器级纪律是"**断言要落在效果上, 不是机制上**", 而
 *   "效果"经常需要**第二个独立来源**交叉核对 ——
 *     · 工位数 ↔ 公告板在册人数
 *     · 界面上的权限值 ↔ 后端 documents 表里的真值
 *     · 观测页 KPI ↔ /api/traces/summary
 *   没有第二个来源, 断言就退化成"断言自己", 守卫会假绿。
 *
 * ⚠️ 为什么走 **request fixture** 而不是 page.evaluate(fetch):
 *   page.evaluate 里的 fetch 走**浏览器同源**, 能自动带上应用 token,
 *   但它绑在某个 page 上, 且每次都要先有页面 —— 用例开头"还没打开应用"
 *   时就调不了。request fixture 直接带 baseURL + 显式 Authorization,
 *   适合"造夹具数据 / 事后核对真值"这两种场景。
 *
 * ⚠️ token 从哪来: **读 authState 落盘的 storageState**, 不硬编码凭据。
 *   硬编码凭据是安全扫描红线(见 authState.ts 文件头)。
 */

import { readFileSync } from 'node:fs'
import type { APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH, STORAGE_KEYS } from './authState'

/** 文档的字段形状 (与 api/documents.ts 的 ImportedDocument 对齐, 只取用得到的)。 */
export interface ProbeDocument {
  id: string
  name: string
  /**
   * ⭐ 8-J 类型检查补上: 后端文档记录**确实带 `type`**(见 app/api/documents.py
   *   里 `doc.get("type", "")` 与预览端点的 `_CONTENT_TYPES` 映射),
   *   而这个接口**漏声明**它 ⇒ 用例里 `doc.type.toUpperCase()` 靠 duck typing
   *   侥幸能跑 ⇒ 一旦后端改字段名, 用例会**在运行时炸**而不是编译期报红。
   */
  type: string
  status: 'processing' | 'ok' | 'partial' | 'error'
  progress: number
  stage: string
  error_msg?: string
  chunk_count: number
  entity_count: number
  relation_count: number
  size: number
  is_public?: 0 | 1
  doc_status?: 'draft' | 'published' | 'archived'
  security_level?: 'public' | 'internal' | 'confidential'
  read_deny_user?: string
  team_id?: string
}

interface StorageStateFile {
  origins?: { origin: string; localStorage?: { name: string; value: string }[] }[]
}

/** 读出 admin 的 access token (来自登录态落盘, 不硬编码)。 */
export function adminToken(): string {
  const state = JSON.parse(readFileSync(AUTH_STATE_PATH, 'utf-8')) as StorageStateFile
  for (const origin of state.origins ?? []) {
    for (const entry of origin.localStorage ?? []) {
      if (entry.name === STORAGE_KEYS.access) return entry.value
    }
  }
  throw new Error(`storageState(${AUTH_STATE_PATH}) 里没有 ${STORAGE_KEYS.access} —— 登录态没落盘`)
}

/** 带 token 的 GET。 */
export async function apiGet<T>(request: APIRequestContext, path: string): Promise<T> {
  const res = await request.get(path, { headers: { Authorization: `Bearer ${adminToken()}` } })
  if (!res.ok()) {
    throw new Error(`GET ${path} → ${res.status()} ${await res.text()}`)
  }
  return (await res.json()) as T
}

/** 带 token 的 GET, 但**不抛** —— 用于"预期 403/404"的核对。 */
export async function apiGetStatus(
  request: APIRequestContext,
  path: string,
): Promise<{ status: number; body: string }> {
  const res = await request.get(path, { headers: { Authorization: `Bearer ${adminToken()}` } })
  return { status: res.status(), body: await res.text() }
}

/**
 * 带 token 的 POST —— **造夹具**用。
 *
 * ⚠️ 为什么造夹具走 API 而不是 UI:
 *   UI 上传/建任务那条路本身另有 spec 在守; 这里的职责是"造数据",
 *   所以走 API。**被测行为**仍然全部走真实 UI —— 这条界线不能混。
 *
 * ⚠️ `timeout` 必须显式给: Playwright 的 APIRequestContext 默认 30s,
 *   而 `POST /api/tasks/{id}/run` 会真的进图跑一遍(本机降级档 ~15-60s)
 *   ⇒ 默认超时会让"造夹具"变成"造夹具失败", 而症状是夹具缺失,
 *   极像产品缺陷。
 */
export async function apiPost<T>(
  request: APIRequestContext,
  path: string,
  body?: unknown,
  options?: { timeout?: number },
): Promise<T> {
  return apiPostWithToken<T>(request, path, adminToken(), body, options)
}

/** 带**指定** token 的 POST —— 造"另一个角色"的夹具时用。 */
export async function apiPostWithToken<T>(
  request: APIRequestContext,
  path: string,
  token: string,
  body?: unknown,
  options?: { timeout?: number },
): Promise<T> {
  const res = await request.post(path, {
    headers: { Authorization: `Bearer ${token}` },
    data: body,
    timeout: options?.timeout ?? 30_000,
  })
  if (!res.ok()) {
    throw new Error(`POST ${path} → ${res.status()} ${await res.text()}`)
  }
  return (await res.json()) as T
}

/** 带**指定** token 的 GET。 */
export async function apiGetWithToken<T>(
  request: APIRequestContext,
  path: string,
  token: string,
): Promise<T> {
  const res = await request.get(path, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok()) {
    throw new Error(`GET ${path} → ${res.status()} ${await res.text()}`)
  }
  return (await res.json()) as T
}

/**
 * 登录换 token —— 用来造"另一个角色"的夹具。
 *
 * ⚠️ 走**前端同源**路径(/api/... 由 vite 代理转发到隔离后端):
 *   与浏览器里那条路完全一致 ⇒ 不会出现"测试连的是另一个后端"这种
 *   本项目最致命的假绿。
 */
export async function apiLogin(
  request: APIRequestContext,
  username: string,
  password: string,
): Promise<string> {
  const res = await request.post('/api/auth/login', {
    data: { username, password },
  })
  if (!res.ok()) {
    throw new Error(`登录 ${username} 失败: ${res.status()} ${await res.text()}`)
  }
  const body = (await res.json()) as { access_token: string }
  return body.access_token
}

/**
 * 带 token 的 DELETE —— **收尾用**(删掉自己造的夹具)。
 *
 * ⚠️ 为什么放在这里而不是各 spec 自己写:
 *   Authorization 头必须**手动加**(request fixture 只有 cookie, 应用认的是
 *   Bearer token) ⇒ 漏一处就是 401, 而症状是"删不掉" —— 极像后端坏了。
 */
export async function apiDelete(request: APIRequestContext, path: string): Promise<boolean> {
  const res = await request.delete(path, { headers: { Authorization: `Bearer ${adminToken()}` } })
  return res.ok()
}

/**
 * 带 token 的 PUT —— **改既有行**用。
 *
 * ⚠️ 为什么需要它(2026-11-02 批次 8-AB):
 *   有些用例要建立的前置是"**某个既有对象处于某个状态**",
 *   而那个状态可能被**别的用例**改掉(共享同一份隔离库) ⇒ 用例必须能
 *   **自己把状态设回去**, 而不是继承它。
 *   例: 扩展源的"从没检测过"(status='unknown')—— 别的 spec 点一次「检测」
 *   就把它落库成 'active'。
 *
 * ⚠️ 只改**这一条**的语义, 不做通用封装: 别的动词/形状留给别的 spec 自己写。
 */
export async function apiPut<T>(
  request: APIRequestContext,
  path: string,
  body?: unknown,
): Promise<T> {
  const res = await request.put(path, {
    headers: { Authorization: `Bearer ${adminToken()}` },
    data: body,
  })
  if (!res.ok()) {
    throw new Error(`PUT ${path} → ${res.status()} ${await res.text()}`)
  }
  return (await res.json()) as T
}

/** 文档列表 (后端真相)。 */
export async function apiDocuments(request: APIRequestContext): Promise<ProbeDocument[]> {
  const data = await apiGet<{ documents: ProbeDocument[] }>(request, '/api/documents')
  return data.documents ?? []
}

/**
 * 造一份夹具文档并等它到**终态**。
 *
 * ⚠️ 为什么用 API 造夹具而不是 UI 上传:
 *   导入流水线要 20 秒左右(要过嵌入模型), 而 UI 上传那条路本身另有
 *   docs.spec.ts 在守。这里的职责是"造数据", 所以走 API。
 *   ⭐ 但**被测行为**仍然全部走真实 UI —— 这条界线不能混。
 *
 * ⚠️ 为什么等终态而不是等"出现就行":
 *   status='processing' 的文档: 预览不可用、删除按钮被禁用、后端也拒删(409)。
 *   拿它当夹具, 后面每一步都会撞在"还没导完"上, 测的就不是我们想测的东西。
 *
 * @returns 终态文档 (status ∈ ok/partial/error)
 */
export async function uploadProbeDocument(
  request: APIRequestContext,
  name: string,
  body: string,
): Promise<ProbeDocument> {
  const res = await request.post('/api/documents/upload', {
    headers: { Authorization: `Bearer ${adminToken()}` },
    multipart: {
      file: { name, mimeType: 'text/markdown', buffer: Buffer.from(body, 'utf-8') },
    },
  })
  if (res.status() !== 200) {
    throw new Error(`上传 ${name} 失败: ${res.status()} ${await res.text()}`)
  }
  const { doc_id: docId } = (await res.json()) as { doc_id: string }

  const deadline = Date.now() + 180_000
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 2000))
    const doc = (await apiDocuments(request)).find((d) => d.id === docId)
    if (doc && doc.status !== 'processing') return doc
  }
  throw new Error(`文档 ${name} (${docId}) 180s 内没到终态 —— 导入流水线卡住了`)
}

/** 删掉一份文档 (收尾用; 后端对 processing 文档会 409)。 */
export async function deleteProbeDocument(
  request: APIRequestContext,
  docId: string,
): Promise<{ status: number; body: string }> {
  const res = await request.delete(`/api/documents/${docId}`, {
    headers: { Authorization: `Bearer ${adminToken()}` },
  })
  return { status: res.status(), body: await res.text() }
}
