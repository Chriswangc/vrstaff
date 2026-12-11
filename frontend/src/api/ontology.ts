/**
 * ============================================================
 * api/ontology.ts — 本体 (ontology) 的 HTTP 封装
 * ============================================================
 *
 * ⭐ 作用: 把后端 `/api/ontology/*` 的**代理面**包成前端能用的类型化调用。
 *   后端是 AO (Auto Ontology) 的**代理**: 术语 / 属性 / 图 / rules / tags / zones
 *   的模型全在 AO 里 ⇒ 本文件**不声明**它们的权威模型, 只声明"前端要用的那几列",
 *   其余字段用索引签名兜住 (AO 加字段时前端不会崩)。
 *
 * ⭐⭐ 为什么**不用** `request()`:
 *   `request()` 的错误路径只取 `err.detail` ⇒ 而本项目的本体端点**不是** FastAPI 的
 *   `{detail}` 形状, 它是 `{error, hint, upstream_status}` (后端自己造的 JSONResponse);
 *   AO 透传过来的又是**第三种**形状 (形状未知)。
 *   ⇒ 用 `requestRaw()` 拿原始 Response, 自己解析 ⇒ 三种形状都能说清楚,
 *     而且**原始响应体一律保留** (AO 的 409 冲突详情必须原样到界面上,
 *     否则用户只能猜「换个 replace 再试」)。
 *
 * ⚠️ 纪律: 本文件**不许**出现裸 fetch —— 401 刷新 / 未授权回调都在
 *   `api/client.ts` 的统一客户端里, 绕过它 = token 过期时把后端英文 detail
 *   直接弹给用户 (仓库已踩过这个坑)。
 *
 * 权限码 (与后端同口径):
 *   · 读 = `ontology:read`
 *   · 写 = `ontology:manage`
 */

import { requestRaw } from './client'

// ============================================================
// 形状
// ============================================================

/** `GET /api/ontology/status` —— **永远 200**（「没配/不可达」是状态不是错误）。 */
export interface OntologyStatus {
  enabled: boolean
  configured: boolean
  reachable: boolean
  base_url: string
  default_connection: string
  pack_id: string
  reason: string
}

/** 一条术语 (AO 侧模型 ⇒ 前端只声明用得上的几列)。 */
export interface OntologyTerm {
  term_id?: string
  id?: string
  name?: string
  description?: string
  name_certified?: boolean
  description_certified?: boolean
  owner_id?: string | null
  [key: string]: unknown
}

/** 术语列表 (AO 原样透传)。⭐ 字段是 `terms` 不是 `data`。 */
export interface OntologyTermList {
  terms: OntologyTerm[]
  total?: number
  column_attribute_counts?: Record<string, number>
  sql_attribute_counts?: Record<string, number>
  related_counts?: Record<string, number>
  [key: string]: unknown
}

/** 一条列属性 (术语下的表/列)。 */
export interface OntologyColumnAttribute {
  attribute_id?: string
  id?: string
  name?: string
  description?: string
  sample_values?: string[] | string | null
  certified?: boolean
  [key: string]: unknown
}

export interface OntologyColumnAttributeList {
  data: OntologyColumnAttribute[]
  count?: number
  total?: number
  [key: string]: unknown
}

/** 一条 SQL 属性。 */
export interface OntologySqlAttribute {
  attribute_id?: string
  id?: string
  name?: string
  description?: string
  expression?: string
  term_id?: string
  source?: string
  certified?: boolean
  owner_id?: string | null
  [key: string]: unknown
}

export interface OntologySqlAttributeList {
  data?: OntologySqlAttribute[]
  sql_attributes?: OntologySqlAttribute[]
  total?: number
  count?: number
  [key: string]: unknown
}

/** 图节点 / 边 (AO 的 exploration 端点形状未知 ⇒ 宽松)。 */
export interface OntologyGraphNode {
  id?: string
  name?: string
  label?: string
  type?: string
  [key: string]: unknown
}

export interface OntologyGraphLink {
  source?: string
  target?: string
  type?: string
  label?: string
  [key: string]: unknown
}

export interface OntologyGraph {
  nodes: OntologyGraphNode[]
  links: OntologyGraphLink[]
  [key: string]: unknown
}

export interface OntologyGraphEnvelope {
  data: OntologyGraph
  [key: string]: unknown
}

/** 数据源连接 (AO 已剥离凭据 ⇒ **没有密码**)。 */
export interface OntologyConnection {
  type?: string
  host?: string
  port?: number
  user?: string
  database?: string
  schema?: string
  schemas?: string[]
  [key: string]: unknown
}

export interface OntologyConnectionRow {
  database_name: string
  connection: OntologyConnection
  [key: string]: unknown
}

export interface OntologyConnectionList {
  data: OntologyConnectionRow[]
  count?: number
  [key: string]: unknown
}

/** 连接测试结果。 */
export interface OntologyConnectionTest {
  success: boolean
  schemas?: string[]
  [key: string]: unknown
}

/** 生成状态。 */
export interface OntologyGenerationStatus {
  running: boolean
  last_success_at?: string | null
  last_failure_at?: string | null
  source?: string
  [key: string]: unknown
}

/** 生成动作的受理结果 (202)。 */
export interface OntologyGenerationAccepted {
  accepted?: boolean
  database_name?: string
  snapshot?: unknown
  backing_snapshot?: unknown
  [key: string]: unknown
}

/** 本地快照清单。 */
export interface OntologySnapshot {
  id: string
  created_at: number
  kind: string
  database_name: string
  format: string
  size: number
  filename: string
  [key: string]: unknown
}

export interface OntologySnapshotList {
  snapshots: OntologySnapshot[]
  count?: number
  [key: string]: unknown
}

// ============================================================
// 错误
// ============================================================

/**
 * ⭐ 后端自造的错误体形状。
 *
 * 后端 `app/api/ontology.py::_error()` 造的形状是 `{error, hint, upstream_status?}`;
 * AO 透传过来的形状**未知** ⇒ 解析器要认得这两种, 并且**一律保留原始文本**。
 */
export interface OntologyErrorBody {
  /** 后端/AO 的错误码 (如 `ontology_not_configured`); 认不出时为空。 */
  code?: string
  /** 面向用户的一句话 (中文优先, 认不出时回落到原始文本)。 */
  message: string
  /** 后端给的补充说明 (可空)。 */
  hint?: string
  /** AO 的原始状态码 —— 只有后端把 AO 的错误翻成 502 时才有。 */
  upstreamStatus?: number
  /** 原始响应体文本 —— **一律保留** (AO 的 409 冲突详情要原样展示)。 */
  raw: string
  /** HTTP 状态码。 */
  status: number
}

/**
 * ⭐ 后端造的那些错误码 → 中文一句话。
 *
 * ⚠️ 这是**文案**层, 不是判据层: 判据 (哪个算「未配置」/「忙」/「需要确认」)
 *   仍以 `code` 为准 ⇒ 这里改字不会改行为。
 */
const ERROR_CODE_MESSAGES: Record<string, string> = {
  ontology_not_configured: '本体服务未配置',
  ontology_user_id_not_configured: '本体服务的 AO 用户 id 未配置',
  ontology_upstream_error: '本体服务(AO)返回错误',
  ontology_snapshot_failed: '生成前的快照落盘失败',
  rebuild_requires_confirm: '重建需要二次确认',
  rebuild_requires_snapshot: '重建需要一份人工导出的新鲜快照',
  rebuild_snapshot_expired: '用于重建的快照已过期',
  generation_already_running: '生成任务已在运行',
  database_name_required: '缺少 database_name',
  unknown_export_format: '未知的导出格式',
  file_required: '缺少要导入的文件',
  empty_body: '导入内容为空',
  databases_must_be_list: 'databases 必须是数组',
}

/**
 * ⭐⭐ 解析一个本体错误响应。
 *
 * 认得三种形状:
 *   ① `{error, hint, upstream_status}` —— 后端自造 (最常见)
 *   ② `{detail}` —— FastAPI 形状 (AO 若是 FastAPI 写的)
 *   ③ `{message}` —— 通用形状
 * ④ 都不是 ⇒ **原样**用响应体文本当消息 (AO 的形状未知 ⇒ 不猜、不丢)。
 *
 * @param status HTTP 状态码
 * @param raw    原始响应体文本 (��论是 JSON 还是纯文本都收)
 */
export function parseOntologyError(status: number, raw: string): OntologyErrorBody {
  const text = (raw ?? '').trim()
  let parsed: unknown = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = null
    }
  }

  const obj =
    parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null

  const rawCode = obj && typeof obj.error === 'string' ? obj.error : undefined
  const hint = obj && typeof obj.hint === 'string' && obj.hint ? obj.hint : undefined
  const upstreamStatus =
    obj && typeof obj.upstream_status === 'number' ? obj.upstream_status : undefined

  let message: string
  if (rawCode) {
    message = ERROR_CODE_MESSAGES[rawCode] ?? rawCode
  } else if (obj && typeof obj.detail === 'string' && obj.detail) {
    message = obj.detail
  } else if (obj && typeof obj.message === 'string' && obj.message) {
    message = obj.message
  } else {
    // ⚠️ 形状认不出 ⇒ **原样**给出去。猜一句"请求失败"会盖掉 AO 的真话。
    message = text || `请求失败 (${status})`
  }

  return { code: rawCode, message, hint, upstreamStatus, raw: text, status }
}

/** ⭐ 本体接口的错误 (带解析出来的错误体)。 */
export class OntologyApiError extends Error {
  readonly status: number
  readonly body: OntologyErrorBody

  constructor(body: OntologyErrorBody) {
    super(body.hint ? `${body.message} —— ${body.hint}` : body.message)
    this.name = 'OntologyApiError'
    this.status = body.status
    this.body = body
  }
}

// ============================================================
// 底层
// ============================================================

/** 本体端点的路径前缀 (`requestRaw` 自己会加 `/api`)。 */
const BASE = '/ontology'

/**
 * ⭐ 一次本体 JSON 调用。
 *
 * ⚠️ 走 `requestRaw` (不是 `request`): 错误体要自己解析 (见文件头注释)。
 */
async function ontologyFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await requestRaw(`${BASE}${path}`, init)
  const raw = await res.text()
  if (!res.ok) {
    throw new OntologyApiError(parseOntologyError(res.status, raw))
  }
  if (!raw) return undefined as T
  try {
    return JSON.parse(raw) as T
  } catch {
    // 成功但不是 JSON —— 原样当文本给出去 (导出走的是另一条路, 这里是兜底)
    return raw as unknown as T
  }
}

/** JSON 请求体 (`requestRaw` 的 withAuth 会给字符串体加 Content-Type)。 */
function jsonInit(method: string, body: unknown): RequestInit {
  return { method, body: JSON.stringify(body) }
}

/** 把一条记录里的 id 取出来 (AO 用 `attribute_id` 还是 `id`, 两种都见过)。 */
export function recordId(record: { id?: string; attribute_id?: string }): string {
  return record.attribute_id ?? record.id ?? ''
}

/** ⭐ 术语列表的 id (AO 的行上可能是 `term_id` 也可能是 `id`)。 */
export function termIdOf(term: OntologyTerm): string {
  return term.term_id ?? term.id ?? ''
}

// ============================================================
// 状态 / 生成 / 快照
// ============================================================

/** `GET /api/ontology/status` —— 永远 200。 */
export function getOntologyStatus(): Promise<OntologyStatus> {
  return ontologyFetch<OntologyStatus>('/status')
}

/** `GET /api/ontology/generation/status`。 */
export function getGenerationStatus(): Promise<OntologyGenerationStatus> {
  return ontologyFetch<OntologyGenerationStatus>('/generation/status')
}

/** `GET /api/ontology/snapshots`。 */
export function listSnapshots(): Promise<OntologySnapshotList> {
  return ontologyFetch<OntologySnapshotList>('/snapshots')
}

/** `POST /api/ontology/generation/start` —— 增量生成 (先自动落快照)。 */
export function startGeneration(databaseName?: string): Promise<OntologyGenerationAccepted> {
  return ontologyFetch<OntologyGenerationAccepted>(
    '/generation/start',
    jsonInit('POST', databaseName ? { database_name: databaseName } : {}),
  )
}

/**
 * `POST /api/ontology/generation/rebuild` —— 全量重建。
 *
 * ⚠️ **二次确认 + 新鲜快照** 是后端的硬闸: 缺 `confirm` / 缺 `snapshot_id`
 *   / 快照过期, 都会被拒 (409)。前端必须如实传, 不许自己"替用户确认"。
 */
export function rebuildGeneration(input: {
  database_name: string
  confirm: true
  snapshot_id: string
}): Promise<OntologyGenerationAccepted> {
  return ontologyFetch<OntologyGenerationAccepted>('/generation/rebuild', jsonInit('POST', input))
}

// ============================================================
// 术语
// ============================================================

/**
 * `GET /api/ontology/terms` —— 术语列表。
 *
 * ⭐ `filter_*` 是**可重复**的多值 query 参数 ⇒ 拼成 `k=v&k=v`。
 */
export function listTerms(
  filters: Record<string, string[] | string | undefined> = {},
): Promise<OntologyTermList> {
  const parts: string[] = []
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined) continue
    const values = Array.isArray(value) ? value : [value]
    for (const v of values) {
      if (v === '') continue
      parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(v)}`)
    }
  }
  const query = parts.length ? `?${parts.join('&')}` : ''
  return ontologyFetch<OntologyTermList>(`/terms${query}`)
}

/** `GET /api/ontology/terms/{id}`。 */
export function getTerm(termId: string): Promise<{ data: OntologyTerm }> {
  return ontologyFetch<{ data: OntologyTerm }>(`/terms/${encodeURIComponent(termId)}`)
}

/** `GET /api/ontology/terms/{id}/column-attributes`。 */
export function listTermColumnAttributes(
  termId: string,
): Promise<OntologyColumnAttributeList> {
  return ontologyFetch<OntologyColumnAttributeList>(
    `/terms/${encodeURIComponent(termId)}/column-attributes`,
  )
}

/** `GET /api/ontology/terms/{id}/details` —— 术语关联的表。 */
export function getTermDetails(
  termId: string,
): Promise<{ data: { tables?: unknown[]; tables_total?: number } }> {
  return ontologyFetch<{ data: { tables?: unknown[]; tables_total?: number } }>(
    `/terms/${encodeURIComponent(termId)}/details`,
  )
}

/** `GET /api/ontology/terms/{id}/path/{other}` —— 两个术语之间的路径。 */
export function getTermPath(termId: string, otherTermId: string): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/terms/${encodeURIComponent(termId)}/path/${encodeURIComponent(otherTermId)}`,
  )
}

/**
 * `PATCH /api/ontology/terms/{id}` —— 改术语。
 *
 * ⚠️ AO 的入参**只有** name / description / name_certified / description_certified /
 *   owner_id —— **没有 synonyms**。多传字段 AO 会拒 (422) ⇒ 不许在这里加。
 */
export function patchTerm(
  termId: string,
  body: {
    name?: string
    description?: string
    name_certified?: boolean
    description_certified?: boolean
    owner_id?: string
  },
): Promise<unknown> {
  return ontologyFetch<unknown>(`/terms/${encodeURIComponent(termId)}`, jsonInit('PATCH', body))
}

/** `PATCH /api/ontology/terms/{id}/column-attributes/{attrId}`。 */
export function patchColumnAttribute(
  termId: string,
  attrId: string,
  body: {
    name?: string
    description?: string
    sample_values?: string[]
    certified?: boolean
  },
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/terms/${encodeURIComponent(termId)}/column-attributes/${encodeURIComponent(attrId)}`,
    jsonInit('PATCH', body),
  )
}

/** `PATCH /api/ontology/nodes/{nodeId}` —— 改目录节点 (表/列)。 */
export function patchNode(
  nodeId: string,
  body: {
    description?: string
    sample_values?: string[]
    description_certified?: boolean
    owner_id?: string
  },
): Promise<unknown> {
  return ontologyFetch<unknown>(`/nodes/${encodeURIComponent(nodeId)}`, jsonInit('PATCH', body))
}

// ============================================================
// 图
// ============================================================

/** `GET /api/ontology/graph/semantic` —— 语义图。 */
export function getSemanticGraph(
  params: Record<string, string | undefined> = {},
): Promise<OntologyGraphEnvelope> {
  return ontologyFetch<OntologyGraphEnvelope>(`/graph/semantic${toQuery(params)}`)
}

/** `GET /api/ontology/graph/data` —— 数据图 (表/列)。 */
export function getDataGraph(
  params: Record<string, string | undefined> = {},
): Promise<OntologyGraphEnvelope> {
  return ontologyFetch<OntologyGraphEnvelope>(`/graph/data${toQuery(params)}`)
}

/** `GET /api/ontology/tables/{id}/details`。 */
export function getTableDetails(tableId: string): Promise<{ data: unknown }> {
  return ontologyFetch<{ data: unknown }>(`/tables/${encodeURIComponent(tableId)}/details`)
}

// ============================================================
// SQL 属性
// ============================================================

/**
 * `GET /api/ontology/sql-attributes` —— 全部 SQL 属性。
 *
 * ⚠️ AO 的列表端点**没有 term 过滤参数** ⇒ 按术语筛选由**前端**做
 *   (`term_id` 在每行上)。这里不假装有那个参数。
 */
export function listSqlAttributes(): Promise<OntologySqlAttributeList> {
  return ontologyFetch<OntologySqlAttributeList>('/sql-attributes')
}

/** 从列表负载里取出 SQL 属性数组 (AO 用的键不统一 ⇒ 两处都认)。 */
export function sqlAttributesOf(list: OntologySqlAttributeList): OntologySqlAttribute[] {
  return list.data ?? list.sql_attributes ?? []
}

/** `GET /api/ontology/sql-attributes/{id}`。 */
export function getSqlAttribute(attrId: string): Promise<{ data: OntologySqlAttribute }> {
  return ontologyFetch<{ data: OntologySqlAttribute }>(
    `/sql-attributes/${encodeURIComponent(attrId)}`,
  )
}

/**
 * `GET /api/ontology/sql-attributes/{id}/description-suggestion`。
 *
 * ⚠️ AO 可能回 `{"data": null}` —— 那是「AO 没有建议」, **不是错误**。
 */
export function getSqlAttributeSuggestion(attrId: string): Promise<{ data: string | null }> {
  return ontologyFetch<{ data: string | null }>(
    `/sql-attributes/${encodeURIComponent(attrId)}/description-suggestion`,
  )
}

/** `POST /api/ontology/sql-attributes/validate` —— 校验 SQL 表达式。 */
export function validateSqlAttribute(body: {
  expression: string
  term_id?: string
  attribute_id?: string
}): Promise<unknown> {
  return ontologyFetch<unknown>('/sql-attributes/validate', jsonInit('POST', body))
}

/** `POST /api/ontology/sql-attributes` —— 新建。 */
export function createSqlAttribute(body: {
  name: string
  description: string
  expression: string
  term_id: string
  source: 'manual'
  owner_id?: string
}): Promise<unknown> {
  return ontologyFetch<unknown>('/sql-attributes', jsonInit('POST', body))
}

/** `PUT /api/ontology/sql-attributes/{id}` —— 整体替换。 */
export function updateSqlAttribute(
  attrId: string,
  body: {
    name: string
    description: string
    expression: string
    term_id: string
    source: string
  },
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/sql-attributes/${encodeURIComponent(attrId)}`,
    jsonInit('PUT', body),
  )
}

/** `PATCH /api/ontology/sql-attributes/{id}` —— 局部更新。 */
export function patchSqlAttribute(
  attrId: string,
  body: { name?: string; description?: string; certified?: boolean; owner_id?: string },
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/sql-attributes/${encodeURIComponent(attrId)}`,
    jsonInit('PATCH', body),
  )
}

/** `DELETE /api/ontology/sql-attributes/{id}`。 */
export function deleteSqlAttribute(attrId: string): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/sql-attributes/${encodeURIComponent(attrId)}`,
    { method: 'DELETE' },
  )
}

// ============================================================
// 连接
// ============================================================

/** `GET /api/ontology/connections` —— 连接清单 (**AO 已剥离凭据** ⇒ 没有密码)。 */
export function listConnections(): Promise<OntologyConnectionList> {
  return ontologyFetch<OntologyConnectionList>('/connections')
}

/** `POST /api/ontology/connections` —— 新增连接 (凭据只转发, 不落库不进日志)。 */
export function createConnection(connection: OntologyConnection): Promise<unknown> {
  return ontologyFetch<unknown>('/connections', jsonInit('POST', { connection }))
}

/** `POST /api/ontology/connections/test` —— 测试连接 (不落库)。 */
export function testConnection(
  connection: OntologyConnection,
  replacing?: string,
): Promise<OntologyConnectionTest> {
  return ontologyFetch<OntologyConnectionTest>(
    '/connections/test',
    jsonInit('POST', replacing ? { connection, replacing } : { connection }),
  )
}

/** `PUT /api/ontology/connections/{database_name}`。 */
export function updateConnection(
  databaseName: string,
  connection: OntologyConnection,
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/connections/${encodeURIComponent(databaseName)}`,
    jsonInit('PUT', { connection }),
  )
}

/** `DELETE /api/ontology/connections/{database_name}`。 */
export function deleteConnection(databaseName: string): Promise<unknown> {
  return ontologyFetch<unknown>(`/connections/${encodeURIComponent(databaseName)}`, {
    method: 'DELETE',
  })
}

// ============================================================
// 导入 / 导出
// ============================================================

/**
 * `POST /api/ontology/model/export` —— 导出模型。
 *
 * ⚠️ 返回的是**二进制/文本原件** (YAML 或 zip), 不是 JSON ⇒ 走 blob 下载。
 * ⭐ `snapshot: true` 时响应头带 `X-VRstaff-Snapshot-Id`。
 */
export async function exportModel(input: {
  databases: string[]
  format?: 'auto_ontology' | 'ossie'
  include_ontology?: boolean
  snapshot?: boolean
}): Promise<{ blob: Blob; filename: string; snapshotId?: string }> {
  const res = await requestRaw(`${BASE}/model/export`, {
    method: 'POST',
    body: JSON.stringify({
      databases: input.databases,
      format: input.format ?? 'auto_ontology',
      include_ontology: input.include_ontology ?? true,
      snapshot: input.snapshot ?? false,
    }),
  })
  // ⭐ 失败 ⇒ 先取**文本** (错误体是 JSON, 要解析出 error/hint)
  if (!res.ok) {
    const raw = await res.text()
    throw new OntologyApiError(parseOntologyError(res.status, raw))
  }
  // ⭐ 成功 ⇒ 取 **blob**: 导出件可能是 zip (二进制) ⇒ 用 text() 解码会毁掉它
  const blob = await res.blob()
  const snapshotId = res.headers.get('X-VRstaff-Snapshot-Id') ?? undefined
  const filename = exportFilename(input.format ?? 'auto_ontology')
  return { blob, filename, snapshotId }
}

/** 导出文件名 (zip / yaml)。 */
function exportFilename(format: 'auto_ontology' | 'ossie'): string {
  return format === 'ossie' ? 'ontology-model.zip' : 'ontology-model.yaml'
}

/**
 * `POST /api/ontology/model/import?replace=&embed=` —— 导入模型。
 *
 * ⚠️ zip / Ossie 必须走 **multipart 的 `file` 字段**; 裸 YAML 走原始 body。
 * ⚠️ 409 / 503 **原样透传** ⇒ 冲突详情要能原样显示 (用户要据此选 replace)。
 */
export async function importModel(input: {
  file?: File
  yaml?: string
  replace?: boolean
  embed?: boolean
}): Promise<unknown> {
  const query = `?replace=${input.replace === false ? 'false' : 'true'}&embed=${
    input.embed === false ? 'false' : 'true'
  }`
  if (input.file) {
    const form = new FormData()
    form.append('file', input.file)
    const res = await requestRaw(`${BASE}/model/import${query}`, {
      method: 'POST',
      body: form,
    })
    const raw = await res.text()
    if (!res.ok) throw new OntologyApiError(parseOntologyError(res.status, raw))
    return parseMaybeJson(raw)
  }
  const yaml = input.yaml ?? ''
  const res = await requestRaw(`${BASE}/model/import${query}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-yaml' },
    body: yaml,
  })
  const raw = await res.text()
  if (!res.ok) throw new OntologyApiError(parseOntologyError(res.status, raw))
  return parseMaybeJson(raw)
}

/** 成功响应里若不是 JSON ⇒ 原样返回文本 (AO 的形状未知, 不猜)。 */
function parseMaybeJson(raw: string): unknown {
  if (!raw) return undefined
  try {
    return JSON.parse(raw)
  } catch {
    return raw
  }
}

// ============================================================
// rules / tags / zones
// ============================================================

/** `GET /api/ontology/rules`。 */
export function listRules(): Promise<unknown> {
  return ontologyFetch<unknown>('/rules')
}

/** `POST /api/ontology/rules`。 */
export function createRule(body: Record<string, unknown>): Promise<unknown> {
  return ontologyFetch<unknown>('/rules', jsonInit('POST', body))
}

/** `PATCH /api/ontology/rules/{id}`。 */
export function patchRule(ruleId: string, body: { name?: string }): Promise<unknown> {
  return ontologyFetch<unknown>(`/rules/${encodeURIComponent(ruleId)}`, jsonInit('PATCH', body))
}

/** `DELETE /api/ontology/rules/{id}`。 */
export function deleteRule(ruleId: string): Promise<unknown> {
  return ontologyFetch<unknown>(`/rules/${encodeURIComponent(ruleId)}`, { method: 'DELETE' })
}

/** `GET /api/ontology/tags`。 */
export function listTags(): Promise<unknown> {
  return ontologyFetch<unknown>('/tags')
}

/** `POST /api/ontology/tags` —— 建标签 (AO 限 25 字符)。 */
export function createTag(body: { name: string }): Promise<unknown> {
  return ontologyFetch<unknown>('/tags', jsonInit('POST', body))
}

/** `PATCH /api/ontology/tags/{id}`。 */
export function patchTag(tagId: string, body: { name: string }): Promise<unknown> {
  return ontologyFetch<unknown>(`/tags/${encodeURIComponent(tagId)}`, jsonInit('PATCH', body))
}

/** `DELETE /api/ontology/tags/{id}`。 */
export function deleteTag(tagId: string): Promise<unknown> {
  return ontologyFetch<unknown>(`/tags/${encodeURIComponent(tagId)}`, { method: 'DELETE' })
}

/** `GET /api/ontology/tags/{id}/targets`。 */
export function listTagTargets(tagId: string): Promise<unknown> {
  return ontologyFetch<unknown>(`/tags/${encodeURIComponent(tagId)}/targets`)
}

/** `POST /api/ontology/tags/{id}/targets` —— 挂标签 (`{type, id}`)。 */
export function addTagTarget(
  tagId: string,
  body: { type: string; id: string },
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/tags/${encodeURIComponent(tagId)}/targets`,
    jsonInit('POST', body),
  )
}

/** `DELETE /api/ontology/tags/{id}/targets/{type}/{itemId}`。 */
export function removeTagTarget(
  tagId: string,
  targetType: string,
  itemId: string,
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/tags/${encodeURIComponent(tagId)}/targets/${encodeURIComponent(targetType)}/${encodeURIComponent(itemId)}`,
    { method: 'DELETE' },
  )
}

/**
 * `GET /api/ontology/zones` —— 分区清单。
 *
 * ⚠️ 整组需要 AO 用户 id ⇒ 没配时后端回 **503 `ontology_user_id_not_configured`**。
 *   那句话要**原样**显示, 不许说成「没有分区」。
 */
export function listZones(uid?: string): Promise<unknown> {
  return ontologyFetch<unknown>(`/zones${toQuery({ uid })}`)
}

/** `POST /api/ontology/zones`。 */
export function createZone(body: Record<string, unknown>): Promise<unknown> {
  return ontologyFetch<unknown>('/zones', jsonInit('POST', body))
}

/** `PATCH /api/ontology/zones/{id}`。 */
export function patchZone(zoneId: string, body: Record<string, unknown>): Promise<unknown> {
  return ontologyFetch<unknown>(`/zones/${encodeURIComponent(zoneId)}`, jsonInit('PATCH', body))
}

/** `PATCH /api/ontology/zones/{id}/status?admin_uid=`。 */
export function patchZoneStatus(
  zoneId: string,
  body: Record<string, unknown>,
  adminUid?: string,
): Promise<unknown> {
  return ontologyFetch<unknown>(
    `/zones/${encodeURIComponent(zoneId)}/status${toQuery({ admin_uid: adminUid })}`,
    jsonInit('PATCH', body),
  )
}

/** `DELETE /api/ontology/zones/{id}`。 */
export function deleteZone(zoneId: string): Promise<unknown> {
  return ontologyFetch<unknown>(`/zones/${encodeURIComponent(zoneId)}`, { method: 'DELETE' })
}

// ============================================================
// 工具
// ============================================================

/** 单值 query 参数 ⇒ `?k=v`。 */
function toQuery(params: Record<string, string | undefined>): string {
  const parts: string[] = []
  for (const [key, value] of Object.entries(params)) {
    if (!value) continue
    parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
  }
  return parts.length ? `?${parts.join('&')}` : ''
}
