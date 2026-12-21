/**
 * api/client.ts — 统一 HTTP 客户端
 * 对应规约: specs/auth-permissions-spec.md 第 5.1 节 (前端 api/client.ts)
 *
 * 功能:
 * 1. 自动加 Authorization: Bearer <access_token> header (从 localStorage 读)
 * 2. 401 时尝试用 refresh_token 换新 access_token, 重发原请求
 * 3. refresh 失败时清 token + 触发 onUnauthorized 回调 (前端跳登录页)
 * 4. SSE 流式响应专用 fetchStream() 透传 token
 */

const ACCESS_KEY = 'vrstaff_access_token'
const REFRESH_KEY = 'vrstaff_refresh_token'

let onUnauthorized: (() => void) | null = null

/** 注册未授权回调 (App.tsx 注册: 跳登录页) */
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_KEY)
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY)
}

export function setTokens(access: string, refresh: string) {
  localStorage.setItem(ACCESS_KEY, access)
  localStorage.setItem(REFRESH_KEY, refresh)
}

export function clearTokens() {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

const BASE_URL = '/api'

/**
 * ⭐ 带 HTTP 状态码的 API 错误 (2026-10-29 批次 8-F 加)。
 *
 * 为什么需要它:
 *   403 与 500 在**界面语义**上完全不同 ——
 *   403 = "你没有权限看这个"(该如实说出来);
 *   500 = "服务端挂了"(该报故障);
 *   而两者以前都塌缩成一句 `new Error(detail)` ⇒ 调用方**无法区分**。
 *   审批中心就吃过这个亏: editor 打开审批中心拿到 403, 被演成
 *   "当前没有待审批的动作" —— 把"我没权限"说成"没有待办"。
 *
 * ⚠️ 继承 Error 而不是替换它: 现有 catch 块全都读 `e.message`,
 *   行为保持不变, 只是多带一个 status。
 */
export class ApiError extends Error {
  readonly status: number
  /** 结构化 detail (新模块的 `{code, message, hint}`); 旧接口为 undefined。 */
  readonly detail?: unknown

  constructor(message: string, status: number, detail?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

/**
 * 这个错误是不是"没有权限" (403)。
 *
 * ⭐ 纯函数, 且是**判定"无权"的唯一出处** ——
 *   调用方不该自己写 `e.status === 403`(那种写法散落 N 处 = 迟早有一处漏)。
 */
export function isForbiddenError(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403
}

/**
 * 发出请求并处理 401 (refresh + 重发), 返回原始 Response。
 * request() / requestRaw() 共用这一套语义 —— 401 时把后端的原始英文
 * detail (如 "Invalid or expired token") 拦在统一翻译层, 不让它漏给 UI。
 */
async function fetchWithAuthRefresh(url: string, options: RequestInit): Promise<Response> {
  // login 请求不需要 auth, 也不应触发 unauthorized handler
  const isAuthFree = url.includes('/auth/login') || url.includes('/auth/refresh')
  const doFetch = () => fetch(`${BASE_URL}${url}`, withAuth(options, isAuthFree))
  let res = await doFetch()
  if (res.status === 401 && getRefreshToken() && !isAuthFree) {
    // 尝试 refresh
    const refreshed = await tryRefresh()
    if (refreshed) {
      res = await doFetch()
    }
  }
  if (res.status === 401 && !isAuthFree) {
    clearTokens()
    onUnauthorized?.()
    throw new ApiError('未登录或登录已过期', 401)
  }
  return res
}

/** 通用 JSON 请求 (带 auth + 自动 refresh) */
export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const res = await fetchWithAuthRefresh(url, options)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    // ⭐ 2026-12-21 评审修复: 新模块错误形状是 `{detail: {code, message, hint}}`;
    //   直接 new ApiError(对象) 会渲染成 "[object Object]"。取 message, 保留原对象作 cause。
    const detail: unknown = err?.detail
    const message =
      typeof detail === 'string'
        ? detail
        : detail && typeof detail === 'object' && 'message' in detail
          ? String((detail as { message?: unknown }).message || `请求失败 (${res.status})`)
          : `请求失败 (${res.status})`
    throw new ApiError(message, res.status, typeof detail === 'object' ? detail : undefined)
  }
  // 204 No Content
  if (res.status === 204) return undefined as T
  return res.json()
}

/**
 * 非 JSON 响应专用 (blob / text / 手动解析)。401 语义与 request() 完全一致。
 * ⭐ 裸 fetch + getAccessToken() 是 401 泄漏的同款事故源 (2026-10-27 走查实测:
 *   documents.ts 绕过统一客户端, token 过期时把后端英文 detail 直接弹给用户),
 *   二进制/文本响应也必须走这里, 不许手写 fetch。
 */
export async function requestRaw(url: string, options: RequestInit = {}): Promise<Response> {
  return fetchWithAuthRefresh(url, options)
}

function withAuth(options: RequestInit, isAuthFree = false): RequestInit {
  const token = getAccessToken()
  // ⚠️ 2026-11-04 (波次三): auth-free 请求(login/refresh)在未登录态调用是
  //   **正常流程**, token 恒为空 —— 对它们告警等于每次登录都在控制台喊
  //   "token 丢了", 纯误导。告警只留给"本该有 token 却没有"的请求。
  if (!token && !isAuthFree) {
    console.warn('[VRstaff] withAuth: token 为空! localStorage keys:',
      Object.keys(localStorage).filter(k => k.startsWith('vrstaff')))
  }
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string> | undefined),
  }
  // JSON 默认头只对字符串体注入; FormData 必须让浏览器自己生成 multipart 头
  if (typeof options.body === 'string' && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json'
  }
  if (token) headers.Authorization = `Bearer ${token}`
  return { ...options, headers }
}

/**
 * ⭐ 2026-12-21 评审修复: 401 刷新**单飞**。
 *   后端 refresh 已改为轮换 + 重用检测: 同一旧 refresh 并发用两次, 第二次会被判
 *   重用并吊销整个令牌族 ⇒ 首屏多个并发请求同时 401 会把用户直接踢下线。
 *   这里让并发 401 共享同一个刷新 Promise, 只发一次 /auth/refresh。
 */
let refreshInFlight: Promise<boolean> | null = null

function tryRefresh(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = doRefresh().finally(() => {
      refreshInFlight = null
    })
  }
  return refreshInFlight
}

async function doRefresh(): Promise<boolean> {
  const refresh = getRefreshToken()
  if (!refresh) return false
  try {
    const res = await fetch(`${BASE_URL}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refresh }),
    })
    if (!res.ok) return false
    const data = await res.json()
    if (data.access_token) {
      localStorage.setItem(ACCESS_KEY, data.access_token)
      if (data.refresh_token) localStorage.setItem(REFRESH_KEY, data.refresh_token)
      return true
    }
    return false
  } catch {
    return false
  }
}

/** 登录 */
export async function login(username: string, password: string) {
  const res = await fetch(`${BASE_URL}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '登录失败' }))
    // ⭐ 与 request() 同一个错误类型 —— 免得将来有人问"为什么登录的错没有 status"
    throw new ApiError(err.detail || `登录失败 (${res.status})`, res.status)
  }
  return res.json()
}

/** 改密 */
export async function changePassword(oldPassword: string, newPassword: string) {
  return request('/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
  })
}

/**
 * ⭐ 当前用户 (角色 / 权限码 / 角色显示名) —— **现查**。
 *
 * 为什么需要它 (2026-10-30 批次 8-O):
 *   登录时前端把 user 写进 localStorage 就冻结了, 而后端每个请求都现查
 *   user_roles ⇒ 管理员改了角色后, **后端立刻生效、界面要重新登录才看得到**。
 *   ⇒ 提权时界面里「运行」按钮不出现(用户以为权限没生效),
 *     降权时按钮还在(点了就 403)。这个端点让"刷新页面"就足以拿到最新角色。
 */
export async function currentUser() {
  return request<{
    id: string
    username: string
    team_id?: string | null
    roles: string[]
    permissions: string[]
    role_labels: Record<string, string>
  }>('/auth/me')
}

/** 登出 */
export async function logout() {
  try {
    await request('/auth/logout', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: getRefreshToken() }),
    })
  } catch {
    // 即使服务端报错, 本地清 token
  }
  clearTokens()
}

/** SSE 流式响应 (token 走 Authorization header)
 *  ⚠️ 2026-11-04: 删除 "?token=" query 传递 —— 本函数用的是 fetch() 而非
 *  EventSource, fetch 完全可以带自定义 header(旧注释的技术依据不成立);
 *  query 里的 token 会落进 uvicorn 访问日志与中间代理日志(波次二 · H4)。
 *  signal: AbortController 信号 — 停止生成用 (Phase 1)
 *
 *  ⭐⭐ 2026-12-16 评审修复: 401 语义与 fetchWithAuthRefresh **完全一致** ——
 *  此前本函数裸 fetch, access token 过期 (TTL 2h) 后对话请求直接 401 失败,
 *  既不 refresh 也不触发 onUnauthorized (同 documents.ts 绕开统一客户端的事故族)。 */
export async function fetchStream(
  url: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<Response> {
  const doFetch = () => {
    const token = getAccessToken()
    return fetch(`${BASE_URL}${url}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
      signal,
    })
  }
  let res = await doFetch()
  if (res.status === 401 && getRefreshToken()) {
    const refreshed = await tryRefresh()
    if (refreshed) {
      res = await doFetch()
    }
  }
  if (res.status === 401) {
    clearTokens()
    onUnauthorized?.()
    throw new ApiError('未登录或登录已过期', 401)
  }
  return res
}
