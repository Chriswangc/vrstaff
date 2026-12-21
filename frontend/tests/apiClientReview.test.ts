/**
 * apiClientReview.test.ts — client.ts 两处评审修复的行为回归 (2026-12-21)
 *
 * 1. 401 刷新单飞: 后端 refresh 已改为轮换 + 重用检测, 并发 401 若各发一次
 *    /auth/refresh, 第二次会被判重用并吊销整个令牌族 ⇒ 用户被踢下线。
 *    ⇒ 并发的 401 必须共享同一个刷新 Promise (只发一次 refresh)。
 * 2. 新模块的结构化错误 `{detail: {code, message, hint}}` 必须渲染成 message 文本,
 *    不能变成 "[object Object]"。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, clearTokens, request, setTokens } from '../src/api/client'

const refreshCalls = () => fetchMockCalls().filter((url) => url.includes('/auth/refresh'))

let calls: string[] = []
function fetchMockCalls(): string[] {
  return calls
}

beforeEach(() => {
  calls = []
  localStorage.clear()
  setTokens('old_access', 'refresh_tok')
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      calls.push(url)
      if (url.includes('/auth/refresh')) {
        return new Response(JSON.stringify({ access_token: 'new_access', refresh_token: 'new_refresh' }), { status: 200 })
      }
      const auth = (init?.headers as Record<string, string> | undefined)?.Authorization ?? ''
      if (auth.endsWith('old_access')) {
        return new Response(JSON.stringify({ detail: 'Invalid or expired token' }), { status: 401 })
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 })
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  clearTokens()
  vi.restoreAllMocks()
})

describe('401 刷新单飞', () => {
  it('多个并发请求同时 401 只发一次 /auth/refresh, 且全部重发成功', async () => {
    const results = await Promise.all([request('/a'), request('/b'), request('/c'), request('/d')])
    expect(results).toEqual([{ ok: true }, { ok: true }, { ok: true }, { ok: true }])
    expect(refreshCalls()).toHaveLength(1)
    // 每个业务请求各重发一次 (401 一次 + 刷新后一次) → 4*2 + 1 次 refresh = 9
    expect(calls).toHaveLength(9)
  })
})

describe('结构化错误 detail', () => {
  it('detail 为 {code,message,hint} 时, ApiError.message 取中文 message 并保留 detail', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(JSON.stringify({ detail: { code: 'crm.record.duplicate', message: '名称已存在', hint: '请先检索重复记录' } }), { status: 409 }),
      ),
    )
    const error = await request('/crm/customers').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    const apiError = error as ApiError
    expect(apiError.status).toBe(409)
    expect(apiError.message).toBe('名称已存在')
    expect((apiError.detail as { code?: string }).code).toBe('crm.record.duplicate')
  })

  it('旧接口字符串 detail 行为不变', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ detail: 'Invalid credentials' }), { status: 401 })),
    )
    const error = await request('/x').catch((e: unknown) => e)
    // 401 且无 refresh 能力 → 统一中文文案; 这里只验证不会变成 [object Object]
    expect((error as ApiError).message).not.toContain('[object Object]')
  })
})
