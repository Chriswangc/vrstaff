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

/** 通用 JSON 请求 (带 auth + 自动 refresh) */
export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  // login 请求不需要 auth, 也不应触发 unauthorized handler
  const isAuthFree = url.includes('/auth/login') || url.includes('/auth/refresh')
  const doFetch = () => fetch(`${BASE_URL}${url}`, withAuth(options))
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
    throw new Error('未登录或登录已过期')
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: '网络错误' }))
    throw new Error(err.detail || `请求失败 (${res.status})`)
  }
  // 204 No Content
  if (res.status === 204) return undefined as T
  return res.json()
}

function withAuth(options: RequestInit): RequestInit {
  const token = getAccessToken()
  if (!token) {
    console.warn('[VRstaff] withAuth: token 为空! localStorage keys:',
      Object.keys(localStorage).filter(k => k.startsWith('vrstaff')))
  }
  return {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
  }
}

async function tryRefresh(): Promise<boolean> {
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
    throw new Error(err.detail || `登录失败 (${res.status})`)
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

/** 登出 */
export async function logout() {
  try {
    await request('/auth/logout', { method: 'POST' })
  } catch {
    // 即使服务端报错, 本地清 token
  }
  clearTokens()
}

/** SSE 流式响应 (token via query string, 因为 EventSource 不支持自定义 header)
 *  signal: AbortController 信号 — 停止生成用 (Phase 1) */
export function fetchStream(url: string, body: unknown, signal?: AbortSignal): Promise<Response> {
  const token = getAccessToken()
  const sep = url.includes('?') ? '&' : '?'
  return fetch(`${BASE_URL}${url}${sep}token=${encodeURIComponent(token || '')}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
}
