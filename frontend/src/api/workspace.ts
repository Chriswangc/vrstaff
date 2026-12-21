/** 工作台聚合接口客户端。对应 GET /api/workspace?perspective=all|team|self。 */

import { request } from './client'

export type WorkspacePerspective = 'all' | 'team' | 'self'

export interface WorkspaceSourceState {
  status: 'ok' | 'error'
  error?: string
}

interface TaskBrief {
  task_id: string
  title: string
  status: string
}

interface ApprovalBrief {
  id: number
  task_title?: string | null
  status: string
}

export interface WorkspaceData {
  perspective: WorkspacePerspective
  generated_at: string
  kpis: {
    equipment_total: number | null
    active_alarms: number | null
    open_work_orders: number | null
    active_tasks: number | null
    pending_approvals: number | null
  }
  equipment: {
    total?: number
    by_state?: Record<string, number>
    active_alarms?: number
    open_work_orders?: number
  }
  tasks: {
    total?: number
    active?: number
    by_status?: Record<string, number>
    recent?: TaskBrief[]
  }
  approvals: { pending?: number; recent?: ApprovalBrief[] }
  crm?: {
    metrics?: Record<string, number>
    recent_activities?: Array<{ id: string; subject: string; type: string }>
    funnel?: Record<string, { count: number; amount: number }>
    perspective_narrowed?: boolean
  }
  sources: Record<'equipment' | 'tasks' | 'approvals' | 'crm', WorkspaceSourceState>
  crm_ready: boolean
}

export async function getWorkspace(perspective: WorkspacePerspective): Promise<WorkspaceData> {
  return request<WorkspaceData>(`/workspace?perspective=${encodeURIComponent(perspective)}`)
}
