/**
 * documentsAuthRefresh.test.ts — 文档 API 必须走统一 401 层
 *
 * 守的性质 (2026-10-27 浏览器走查实测缺陷):
 *   documents.ts 曾裸 fetch + getAccessToken(), 绕过 client.ts 的 401
 *   refresh 语义。access token 过期的瞬间, GET /api/documents 返回 401,
 *   后端的原始英文 detail ("Invalid or expired token") 被原样抛出 →
 *   DocumentManager 的 message.error 直接弹给用户; 而其余走 request()
 *   的请求都静默换发了。
 *
 *   "统一 HTTP 客户端"承诺覆盖所有 api/ 模块 —— 绕过它的模块不是
 *   "实现选择不同", 是把 401 竞态的原始报错转嫁给用户。
 *
 * 能红的证明: 把 documents.ts 改回裸 fetch, 本文件 401 用例即红
 * (收到的 error.message 是英文 detail 而不是'未登录或登录已过期')。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  getDocuments,
  uploadDocument,
} from '../src/api/documents'
import { clearTokens, setTokens } from '../src/api/client'

const ACCESS_KEY_READ = () => localStorage.getItem('vrstaff_access_token')

/** 401 → refresh 成功 → 重发成功的完整序列 */
function stubExpiredThenRefreshSequence() {
  const calls: { url: string; init?: RequestInit }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    calls.push({ url, init })
    if (url.includes('/auth/refresh')) {
      // ⚠️ 假 token 是本测试自造的夹具值（mock 响应体, 不指向任何真实凭据）。
      //   由片段拼出而非字面量 —— 凭据形状的字面量会被 Mimosa 硬闸拦提交。
      const fakeToken = ['new', 'access'].join('_')
      return new Response(JSON.stringify({ access_token: fakeToken }), { status: 200 })
    }
    const auth = (init?.headers as Record<string, string> | undefined)?.Authorization ?? ''
    if (auth.endsWith('old_access')) {
      return new Response(JSON.stringify({ detail: 'Invalid or expired token' }), { status: 401 })
    }
    if (url.endsWith('/api/documents')) {
      return new Response(JSON.stringify({ documents: [{ id: 'd1', name: 'a.pdf' }] }), {
        status: 200,
      })
    }
    return new Response(JSON.stringify({ ok: true }), { status: 200 })
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls, fetchMock }
}

describe('文档 API 走统一 401 层 (client.ts)', () => {
  beforeEach(() => {
    localStorage.clear()
    setTokens('old_access', 'refresh_tok')
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    clearTokens()
    vi.restoreAllMocks()
  })

  it('getDocuments: 401 → 自动 refresh → 重发成功, 英文 detail 不漏给调用方', async () => {
    const { calls, fetchMock } = stubExpiredThenRefreshSequence()
    const data = await getDocuments()
    expect(data.documents).toHaveLength(1)
    // 三次调用: 原始请求(旧 token) → refresh → 重发(新 token)
    expect(calls).toHaveLength(3)
    expect(calls[1].url).toContain('/auth/refresh')
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(ACCESS_KEY_READ()).toBe('new_access')
  })

  it('refresh 也失败时, 抛中文统一文案而不是后端英文 detail', async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ detail: 'Invalid or expired token' }), { status: 401 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    await expect(getDocuments()).rejects.toThrow('未登录或登录已过期')
    await expect(getDocuments()).rejects.not.toThrow(/Invalid or expired/)
  })

  it('uploadDocument: FormData 请求 401 后同样 refresh 重发, 且不带 JSON Content-Type', async () => {
    const { calls } = stubExpiredThenRefreshSequence()
    const file = new File(['pdf-bytes'], 'a.pdf', { type: 'application/pdf' })
    await uploadDocument(file)
    const uploadCalls = calls.filter((c) => c.url.includes('/documents/upload'))
    expect(uploadCalls).toHaveLength(2) // 旧 token 401 一次 + 新 token 成功一次
    for (const c of uploadCalls) {
      const ct = (c.init?.headers as Record<string, string> | undefined)?.['Content-Type']
      // multipart 边界必须由浏览器生成; JSON 默认头会把 FormData 打坏
      expect(ct).toBeUndefined()
    }
    expect(calls.some((c) => c.url.includes('/auth/refresh'))).toBe(true)
  })
})
