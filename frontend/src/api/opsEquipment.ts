/** 设备报警与检修工单 API（写操作经 ActionBus）。 */

import { request } from './client'
import type { AlarmRow, WorkOrderRow } from './operations'

export interface ActionOutcome {
  status: string
  needs_approval: boolean
  reason: string
  action_row_id?: number
  result?: unknown
}

export async function listAlarms(status?: string) {
  const q = status ? `?status=${encodeURIComponent(status)}` : ''
  return request<{ alarms: AlarmRow[]; total: number }>(`/alarms${q}`)
}

export async function ackAlarm(id: number) {
  return request<ActionOutcome>(`/alarms/${id}/ack`, { method: 'POST' })
}

export async function listWorkOrders(status?: string) {
  const q = status ? `?status=${encodeURIComponent(status)}` : ''
  return request<{ work_orders: WorkOrderRow[]; total: number }>(`/work-orders${q}`)
}

export async function createWorkOrder(data: { asset_no: string; type: string; priority?: string; description?: string }) {
  return request<ActionOutcome>('/work-orders', { method: 'POST', body: JSON.stringify(data) })
}

export async function closeWorkOrder(id: number) {
  return request<ActionOutcome>(`/work-orders/${id}/close`, { method: 'POST' })
}
