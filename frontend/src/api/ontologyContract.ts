/**
 * ============================================================
 * api/ontologyContract.ts — L2 本体契约 REST 客户端
 * ============================================================
 *
 * 对应后端 `backend/app/api/ontology_contract.py`:
 *   · GET  /api/ontology/contract                            读取契约 + 版本 + 原文
 *   · PUT  /api/ontology/contract                            保存修订（base_version）
 *   · POST /api/ontology/contract/alignments/{id}/review      对齐复核批准/驳回
 *   · POST /api/ontology/draft-import                         AO 离线初稿（草案 + diff）
 *
 * ⚠️ 后端错误体是 JSON（`{error, hint, ...}`），而 client.ts 的 ApiError 只取
 *   `detail` ⇒ 这里用 requestRaw 读原文，把 `hint` / `errors` 拼进可读消息。
 */

import { ApiError, requestRaw } from './client'

// ------------------------------------------------------------
// 类型
// ------------------------------------------------------------

export interface ContractAttribute {
  id: string
  type: string
  unit?: string
  source?: string
  description?: string
  mapped_by?: string
}

export interface ContractObject {
  id: string
  label?: string
  description?: string
  identity?: string[] | string
  attributes?: ContractAttribute[]
  states_ref?: string
  aliases?: string[]
}

export interface ContractRelation {
  id: string
  from: string
  to: string
  label?: string
  source?: string
  description?: string
}

export interface ContractConstraintEffect {
  forbid_actions?: string[]
  require_actions?: string[]
}

export interface ContractConstraint {
  id: string
  scope?: string
  when?: string
  effect?: ContractConstraintEffect | string
  severity?: string
  message?: string
  evidence?: string
  mechanism_ref?: string
  description?: string
}

export interface ContractAction {
  id: string
  label?: string
  scope?: string
  description?: string
  risk?: string
  approval?: string
  tool?: string
  preconditions?: (string | { state_in?: string[] })[]
  interlock_refs?: string[]
  effects?: Record<string, unknown>
  params_schema?: Record<string, unknown>
}

export interface ContractStateMachine {
  initial?: string
  states?: string[]
  transitions?: { from: string; to: string; via?: string[]; guard?: string }[]
}

export interface ContractAlignment {
  id: string
  from: string
  to: string
  type: string
  condition?: string
  confidence?: number
  source?: string
  review?: string
  description?: string
}

export interface ContractInterlock {
  id: string
  scope?: string
  when?: string
  forbid_actions?: string[]
  message?: string
  evidence?: string
}

export interface OntologyContract {
  version: number | string
  objects?: ContractObject[]
  relations?: ContractRelation[]
  constraints?: ContractConstraint[]
  actions?: ContractAction[]
  states?: Record<string, ContractStateMachine>
  alignments?: ContractAlignment[]
  interlocks?: ContractInterlock[]
}

export interface ContractBundle {
  version: string
  path: string
  contract: OntologyContract
  yaml: string
}

export interface AlignmentReviewResult extends ContractBundle {}

export interface DraftDiffEntry {
  section: string
  id: string
  change: string
  fields?: string[]
}

export interface DraftImportResult {
  draft_id?: string
  base_version?: string
  draft_yaml?: string
  diff?: DraftDiffEntry[]
  warnings?: string[]
  unmapped_terms?: unknown[]
  unmapped_rules?: unknown[]
  limitations?: string[]
  saved_to?: string
  metadata_path?: string
  [key: string]: unknown
}

// ------------------------------------------------------------
// 错误解析
// ------------------------------------------------------------

export interface ContractErrorBody {
  error?: string
  hint?: string
  errors?: { field: string; message: string }[]
  current_version?: string
  upstream_status?: number
  endpoint?: string
}

export class ContractApiError extends Error {
  status: number
  body: ContractErrorBody

  constructor(status: number, body: ContractErrorBody, message: string) {
    super(message)
    this.name = 'ContractApiError'
    this.status = status
    this.body = body
  }
}

async function contractFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await requestRaw(path, init)
  } catch (e) {
    if (e instanceof ApiError) throw e
    throw new ContractApiError(0, {}, `网络错误: ${(e as Error)?.message ?? e}`)
  }
  const text = await res.text()
  let parsed: unknown
  try {
    parsed = text ? JSON.parse(text) : {}
  } catch {
    parsed = { detail: text }
  }
  if (!res.ok) {
    const raw = (parsed ?? {}) as ContractErrorBody & { detail?: string }
    const body: ContractErrorBody = {
      error: raw.error,
      hint: raw.hint ?? raw.detail,
      errors: raw.errors,
      current_version: raw.current_version,
      upstream_status: raw.upstream_status,
      endpoint: raw.endpoint,
    }
    const parts = [body.hint || body.error || `请求失败 (${res.status})`]
    if (body.errors?.length) {
      parts.push(body.errors.map((e) => `${e.field}: ${e.message}`).join('；'))
    }
    throw new ContractApiError(res.status, body, parts.join(' — '))
  }
  return parsed as T
}

function jsonInit(method: string, body: unknown): RequestInit {
  return {
    method,
    body: JSON.stringify(body),
  }
}

// ------------------------------------------------------------
// 端点
// ------------------------------------------------------------

export function getContract(): Promise<ContractBundle> {
  return contractFetch<ContractBundle>('/ontology/contract')
}

export function saveContract(baseVersion: string, yaml: string): Promise<ContractBundle> {
  return contractFetch<ContractBundle>(
    '/ontology/contract',
    jsonInit('PUT', { base_version: baseVersion, yaml }),
  )
}

export function reviewAlignment(
  alignmentId: string,
  review: 'pending' | 'approved' | 'rejected',
  baseVersion: string,
): Promise<AlignmentReviewResult> {
  return contractFetch<AlignmentReviewResult>(
    `/ontology/contract/alignments/${encodeURIComponent(alignmentId)}/review`,
    jsonInit('POST', { review, base_version: baseVersion }),
  )
}

export function draftImport(params: {
  databaseName?: string
  baseVersion?: string
}): Promise<DraftImportResult> {
  const body: Record<string, string> = {}
  if (params.databaseName) body.database_name = params.databaseName
  if (params.baseVersion) body.base_version = params.baseVersion
  return contractFetch<DraftImportResult>('/ontology/draft-import', jsonInit('POST', body))
}
