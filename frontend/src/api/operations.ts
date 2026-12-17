/**
 * ============================================================
 * api/operations.ts — 运维工作台只读数据面客户端
 * ============================================================
 *
 * 对应后端 `backend/app/api/operations.py`:
 *   · GET /api/devices                       设备台账（含当前状态）
 *   · GET /api/devices/{asset_no}            设备详情（测点时序/告警/工单/拓扑）
 *   · GET /api/mechanism                     机理规则（阈值/公式/故障树）
 *   · GET /api/audit/actions                 全局动作账本
 *   · GET /api/audit/verifications           执行后复核事件
 *
 * ⚠️ 路径不带 `/api` 前缀 —— `client.ts` 的 BASE_URL 已统一拼接。
 * ⚠️ "取不到" 与 "没有" 是两件事：调用方按抛出的 ApiError 显式区分。
 */

import { request } from './client'

// ------------------------------------------------------------
// 设备
// ------------------------------------------------------------

export interface DeviceState {
  asset_no: string
  state: string
  last_command_id?: string | null
  updated_at: string
}

export interface DeviceRow {
  asset_no: string
  name: string
  category: string
  criticality: string
  location: string
  parent_asset_no: string | null
  state: DeviceState | null
}

export interface DeviceListResponse {
  devices: DeviceRow[]
  total: number
}

export interface MeasurementPoint {
  point_code: string
  asset_no: string
  medium: string
  unit: string
  normal_min: number | null
  normal_max: number | null
}

export interface SeriesPoint {
  ts: string
  value: number
}

export interface AlarmRow {
  id: number
  alarm_time: string
  device_key: string
  point_code: string
  alarm_code: string
  severity: string
  message: string
  status: string
}

export interface WorkOrderRow {
  id: number
  device_ref: string
  asset_no: string | null
  type: string
  priority: string
  status: string
  description: string
  created_at: string
  closed_at: string | null
}

export interface InspectionRow {
  id: number
  work_order_id: number | null
  asset_no: string
  inspector: string
  inspected_at: string
  result: string
  notes: string
}

export interface TopologyNode {
  asset_no: string
  name: string | null
  category: string | null
}

export interface DeviceDetail {
  equipment: DeviceRow & { measurement_points: MeasurementPoint[] }
  state: DeviceState | null
  latest_values: Record<string, number>
  series: Record<string, SeriesPoint[]>
  alarms: AlarmRow[]
  work_orders: WorkOrderRow[]
  inspections: InspectionRow[]
  topology: { parent: TopologyNode | null; children: TopologyNode[] }
}

export async function getDevices(params?: {
  category?: string
  criticality?: string
  limit?: number
}): Promise<DeviceListResponse> {
  const q = new URLSearchParams()
  if (params?.category) q.set('category', params.category)
  if (params?.criticality) q.set('criticality', params.criticality)
  if (params?.limit) q.set('limit', String(params.limit))
  const qs = q.toString()
  return request<DeviceListResponse>(`/devices${qs ? `?${qs}` : ''}`)
}

export async function getDeviceDetail(assetNo: string): Promise<DeviceDetail> {
  return request<DeviceDetail>(`/devices/${encodeURIComponent(assetNo)}`)
}

// ------------------------------------------------------------
// 机理规则
// ------------------------------------------------------------

export interface MechanismThresholdRule {
  id: string
  label: string
  kind: 'threshold'
  description: string
  input: string
  op: string
  value: number
  unit: string
  severity: string
  message: string
  evidence: string
}

export interface MechanismFormulaRule {
  id: string
  label: string
  kind: 'formula'
  description: string
  inputs: { name: string; type: string; unit: string; description: string }[]
  expr: string
  outputs: Record<string, string>
  thresholds: {
    op: string
    value: number
    severity: string
    message: string
    evidence: string
    mechanism_ref: string
  }[]
  evidence: string
}

export type MechanismRule = MechanismThresholdRule | MechanismFormulaRule

export interface FaultTree {
  id: string
  label: string
  symptom: string
  description: string
  keywords: string[]
  causes: { name: string; description: string; evidence: string }[]
  evidence_required: string[]
  actions: string[]
  related_mechanisms: string[]
}

export interface MechanismResponse {
  configured: boolean
  path: string
  version: number | null
  mechanisms: MechanismRule[]
  fault_trees: FaultTree[]
}

export async function getMechanism(): Promise<MechanismResponse> {
  return request<MechanismResponse>('/mechanism')
}

// ------------------------------------------------------------
// 审计账本 / 复核事件
// ------------------------------------------------------------

export interface AuditActionRow {
  id: number
  task_id: string
  step_index: number
  server_id: string
  tool_name: string
  args_json: string
  risk_level: string
  status: string
  idempotency_key: string
  result_json: string
  error: string | null
  approved_by: string | null
  approved_at: string | null
  created_at: string
  executed_at: string | null
}

export interface VerificationRow {
  id: number
  task_id: string
  action_id: string
  expected: Record<string, unknown>
  actual: Record<string, unknown>
  verdict: string
  at: string
}

export async function listAuditActions(params?: {
  status?: string
  risk_level?: string
  limit?: number
}): Promise<{ actions: AuditActionRow[]; total: number }> {
  const q = new URLSearchParams()
  if (params?.status) q.set('status', params.status)
  if (params?.risk_level) q.set('risk_level', params.risk_level)
  if (params?.limit) q.set('limit', String(params.limit))
  const qs = q.toString()
  return request<{ actions: AuditActionRow[]; total: number }>(
    `/audit/actions${qs ? `?${qs}` : ''}`,
  )
}

export async function listAuditVerifications(params?: {
  task_id?: string
  action_id?: string
  limit?: number
}): Promise<{ verifications: VerificationRow[]; total: number }> {
  const q = new URLSearchParams()
  if (params?.task_id) q.set('task_id', params.task_id)
  if (params?.action_id) q.set('action_id', params.action_id)
  if (params?.limit) q.set('limit', String(params.limit))
  const qs = q.toString()
  return request<{ verifications: VerificationRow[]; total: number }>(
    `/audit/verifications${qs ? `?${qs}` : ''}`,
  )
}
