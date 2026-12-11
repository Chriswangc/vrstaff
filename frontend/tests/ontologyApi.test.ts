/**
 * ============================================================
 * ontologyApi.test.ts — 本体 API 层的契约守卫
 * ============================================================
 *
 * ⭐ 守的是三件事:
 *   1. **错误体解析**: 本项目的本体端点不是 FastAPI 的 `{detail}` 形状,
 *      而是 `{error, hint, upstream_status}` (后端自造) 与 AO 透传的未知形状
 *      ⇒ 解析器必须三种都认得, 并且**一律保留原始响应体**
 *      (AO 的 409 冲突详情要原样到界面上)。
 *   2. **不许裸 fetch**: 401 刷新 / 未授权回调都在 api/client.ts 的统一客户端里,
 *      绕过它 = token 过期时把后端英文 detail 直接弹给用户。
 *   3. **AO 的入参边界**: `PATCH /api/terms/{id}` 只接受 name / description /
 *      name_certified / description_certified / owner_id —— **没有 synonyms**
 *      ⇒ 前端封装不许偷偷多传一个字段 (AO 会 422)。
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const mockClient = vi.hoisted(() => ({ requestRaw: vi.fn(), request: vi.fn() }))

vi.mock('../src/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/client')>()
  return { ...actual, requestRaw: mockClient.requestRaw, request: mockClient.request }
})

import {
  OntologyApiError,
  exportModel,
  listTerms,
  listSqlAttributes,
  patchTerm,
  parseOntologyError,
  sqlAttributesOf,
  termIdOf,
} from '../src/api/ontology'

const SRC = join(__dirname, '..', 'src')

/** 造一个 fetch 风格的 Response 替身。 */
function response(body: unknown, status = 200, headers: Record<string, string> = {}) {
  const text = typeof body === 'string' ? body : JSON.stringify(body)
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers(headers),
    text: async () => text,
    blob: async () => new Blob([text]),
  } as unknown as Response
}

beforeEach(() => {
  vi.clearAllMocks()
})

// ============================================================
// 一、错误体解析
// ============================================================

describe('本体错误体解析 (三种形状 + 原文保留)', () => {
  it('⭐⭐ 后端自造形状 {error, hint, upstream_status} ⇒ 认得错误码, 保留 hint 与原文', () => {
    const raw = JSON.stringify({
      error: 'ontology_upstream_error',
      hint: 'AO 返回服务端错误',
      upstream_status: 500,
    })
    const body = parseOntologyError(502, raw)
    expect(body.code).toBe('ontology_upstream_error')
    expect(body.message).toBe('本体服务(AO)返回错误')
    expect(body.hint).toBe('AO 返回服务端错误')
    expect(body.upstreamStatus).toBe(500)
    expect(body.status).toBe(502)
    // ⭐ 原始响应体**一律保留** (AO 的冲突详情要原样展示)
    expect(body.raw).toBe(raw)
  })

  it('⭐ FastAPI 形状 {detail} ⇒ 认得, 不当成未知形状', () => {
    const body = parseOntologyError(403, JSON.stringify({ detail: '没有权限' }))
    expect(body.message).toBe('没有权限')
    expect(body.code).toBeUndefined()
  })

  it('⭐ 通用形状 {message} ⇒ 认得', () => {
    const body = parseOntologyError(400, JSON.stringify({ message: '字段不合法' }))
    expect(body.message).toBe('字段不合法')
  })

  it('⭐⭐ 认不出的形状 ⇒ **原样**给出去, 不猜一句「请求失败」', () => {
    const body = parseOntologyError(409, 'AO says: conflict on db "orders"')
    expect(body.message).toBe('AO says: conflict on db "orders"')
    expect(body.raw).toBe('AO says: conflict on db "orders"')
  })

  it('⭐ 空响应体 ⇒ 退回到状态码, 不留空消息', () => {
    const body = parseOntologyError(500, '')
    expect(body.message).toContain('500')
    expect(body.raw).toBe('')
  })

  it('⭐⭐ 已知错误码 ⇒ 给一句中文 (而不是裸 code)', () => {
    const body = parseOntologyError(503, JSON.stringify({ error: 'ontology_not_configured' }))
    expect(body.message).toBe('本体服务未配置')
  })
})

// ============================================================
// 二、传输纪律
// ============================================================

describe('本体 API 的传输纪律', () => {
  it('⭐⭐⭐ 源码里**没有裸 fetch** (401 刷新必须走统一客户端)', () => {
    const src = readFileSync(join(SRC, 'api', 'ontology.ts'), 'utf-8')
    // 剥注释再扫 (注释里提到 fetch 是正常写法)
    const code = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')
    expect(code, 'api/ontology.ts 里出现了裸 fetch ⇒ 绕过统一客户端').not.toMatch(/\bfetch\s*\(/)
    expect(code).not.toMatch(/XMLHttpRequest/)
  })

  it('⭐⭐ 只用 requestRaw (不走 request): 错误体要自己解析', async () => {
    mockClient.requestRaw.mockResolvedValue(response({ terms: [], total: 0 }))
    await listTerms()
    expect(mockClient.requestRaw).toHaveBeenCalledTimes(1)
    expect(mockClient.request, 'request() 的错误路径只取 err.detail ⇒ 本体端点不适用').not.toHaveBeenCalled()
  })
})

// ============================================================
// 三、端点与形状
// ============================================================

describe('本体端点封装', () => {
  it('⭐⭐ 术语列表走 GET /ontology/terms, 并把 terms 交给调用方', async () => {
    mockClient.requestRaw.mockResolvedValue(response({ terms: [{ term_id: 't1' }], total: 1 }))
    const res = await listTerms()
    expect(mockClient.requestRaw).toHaveBeenCalledWith('/ontology/terms', expect.anything())
    expect(res.terms).toHaveLength(1)
    expect(res.total).toBe(1)
  })

  it('⭐⭐ 多值 query 参数拼成**重复**的 key (AO 的 filter_* 是可重复参数)', async () => {
    mockClient.requestRaw.mockResolvedValue(response({ terms: [] }))
    await listTerms({ filter_type: ['a', 'b'] })
    const url = mockClient.requestRaw.mock.calls[0][0] as string
    expect(url).toBe('/ontology/terms?filter_type=a&filter_type=b')
  })

  it('⭐⭐ 失败 ⇒ 抛 OntologyApiError, 且**带上解析出来的错误体**', async () => {
    mockClient.requestRaw.mockResolvedValue(
      response({ error: 'ontology_not_configured', hint: 'AO_BASE_URL 缺' }, 503),
    )
    await expect(listTerms()).rejects.toBeInstanceOf(OntologyApiError)
    try {
      await listTerms()
    } catch (e) {
      const err = e as OntologyApiError
      expect(err.status).toBe(503)
      expect(err.body.code).toBe('ontology_not_configured')
      expect(err.body.hint).toBe('AO_BASE_URL 缺')
      expect(err.body.raw).toContain('ontology_not_configured')
    }
  })

  it('⭐⭐⭐ 改术语的请求体**只有 AO 接受的那几列** (没有 synonyms)', async () => {
    mockClient.requestRaw.mockResolvedValue(response({ data: {} }))
    await patchTerm('t1', {
      name: '订单',
      description: '订单实体',
      name_certified: true,
      description_certified: false,
      owner_id: 'u1',
    })
    const [url, init] = mockClient.requestRaw.mock.calls[0]
    expect(url).toBe('/ontology/terms/t1')
    expect(init.method).toBe('PATCH')
    const body = JSON.parse(init.body as string)
    expect(Object.keys(body).sort()).toEqual([
      'description',
      'description_certified',
      'name',
      'name_certified',
      'owner_id',
    ])
    // ⭐ 源码里也不许出现 synonyms (界面上不许有存不下的字段)
    expect(body.synonyms).toBeUndefined()
    // ⚠️ 剥注释再扫 —— 注释里写「没有 synonyms 字段」是**说明**, 不是字段
    const detailSrc = readFileSync(join(SRC, 'components', 'OntologyDetailBody.tsx'), 'utf-8')
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/^[ \t]*\/\/.*$/gm, '')
    expect(detailSrc, '术语编辑区出现了 synonyms ⇒ AO 会 422').not.toMatch(/synonym/i)
  })

  it('⭐ SQL 属性列表的两处键都认 (AO 的键不统一)', () => {
    expect(sqlAttributesOf({ data: [{ name: 'a' }] })).toHaveLength(1)
    expect(sqlAttributesOf({ sql_attributes: [{ name: 'b' }] })).toHaveLength(1)
    expect(sqlAttributesOf({})).toEqual([])
  })

  it('⭐ 术语 id 两个字段都认 (AO 的行上可能是 term_id 也可能是 id)', () => {
    expect(termIdOf({ term_id: 't1' })).toBe('t1')
    expect(termIdOf({ id: 't2' })).toBe('t2')
    expect(termIdOf({})).toBe('')
  })

  it('⭐⭐ 导出走 blob 下载, 并带回后端给的快照 id', async () => {
    mockClient.requestRaw.mockResolvedValue(
      response('name: order\n', 200, { 'X-VRstaff-Snapshot-Id': 'snap-1' }),
    )
    const res = await exportModel({ databases: ['orders'], format: 'auto_ontology' })
    expect(res.filename).toBe('ontology-model.yaml')
    expect(res.snapshotId).toBe('snap-1')
    expect(res.blob.size).toBeGreaterThan(0)
  })

  it('⭐⭐ 导出失败 ⇒ 抛的是**解析过的**错误 (不是裸 Response)', async () => {
    mockClient.requestRaw.mockResolvedValue(
      response({ error: 'unknown_export_format', hint: '未知格式' }, 422),
    )
    await expect(exportModel({ databases: [] })).rejects.toBeInstanceOf(OntologyApiError)
  })
})
