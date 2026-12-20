/**
 * ============================================================
 * AuditLedgerPanel.tsx — 审计与观测 · 动作账本 + 执行后复核事件
 * ============================================================
 *
 * 数据源（后端 `app/api/operations.py`，权限 audit:read）:
 *   GET /api/audit/actions?status=&risk_level=&limit=
 *   GET /api/audit/verifications?task_id=&action_id=&limit=
 *
 * ⭐ 两条纪律:
 *   1. 「取不到」与「没有」分开: 失败走 FetchNotice(error), 真空走
 *      PageEmpty(panel), 判定收口在 fetchState.ts::fetchPhase。
 *   2. 动作结局用 actionTone, 风险档用 riskTone —— 语义色只出 theme/semantic.ts。
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Button, Select } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import {
  listAuditActions,
  listAuditVerifications,
  type AuditActionRow,
  type VerificationRow,
} from '../api/operations'
import SemanticTag from './SemanticTag'
import { actionTone, riskTone } from '../theme/semantic'
import { DataTable, PageToolbar, Pagination, StatusTag, type StatusTone } from './ui'
import { fetchPhase } from './fetchState'

const ACTION_STATUSES = [
  'EXECUTED',
  'FAILED',
  'REJECTED',
  'PENDING_APPROVAL',
  'INTERLOCKED',
  'DENIED',
]

const RISK_LEVELS = ['READ', 'WRITE', 'EXTERNAL', 'DESTRUCTIVE']

const VERDICT_TONE: Record<string, StatusTone> = {
  ok: 'success',
  pass: 'success',
  matched: 'success',
  mismatch: 'danger',
  failed: 'danger',
  fail: 'danger',
}

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  return String(iso).replace('T', ' ').slice(0, 19)
}

function shortJson(v: unknown): string {
  if (v == null) return '—'
  if (typeof v === 'string') return v
  try {
    return JSON.stringify(v)
  } catch {
    return String(v)
  }
}

/** 全局动作账本（跨任务，按 id 倒序）。 */
export function ActionsLedgerPanel() {
  const [rows, setRows] = useState<AuditActionRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | undefined>(undefined)
  const [riskLevel, setRiskLevel] = useState<string | undefined>(undefined)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await listAuditActions({ status, risk_level: riskLevel, limit: 100 })
      setRows(res.actions)
    } catch (e: unknown) {
      setRows([])
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [status, riskLevel])

  useEffect(() => {
    void load()
  }, [load])

  const visibleRows = useMemo(() => rows.slice((page - 1) * pageSize, page * pageSize), [rows, page, pageSize])
  const phase = fetchPhase({ loading, error, count: rows.length })

  return (
    <div className="workforce-obs-column" data-testid="audit-ledger-panel">
      <PageToolbar
        filters={<>
        <Select
          size="small"
          allowClear
          placeholder="动作结局"
          value={status}
          onChange={(v) => setStatus(v)}
          options={ACTION_STATUSES.map((s) => ({ value: s, label: s }))}
          className="fe-select-cap"
          aria-label="按动作结局筛选"
        />
        <Select
          size="small"
          allowClear
          placeholder="风险档"
          value={riskLevel}
          onChange={(v) => setRiskLevel(v)}
          options={RISK_LEVELS.map((s) => ({ value: s, label: s }))}
          className="fe-select-cap"
          aria-label="按风险档筛选"
        />
        </>}
        actions={<Button icon={<ReloadOutlined />} onClick={() => { setPage(1); void load() }}>
          刷新
        </Button>}
      />

      <DataTable<AuditActionRow>
          rowKey="id"
          loading={loading}
          dataSource={visibleRows}
          pagination={false}
          error={phase === 'error' ? error : null}
          onRetry={() => void load()}
          emptyText="还没有动作账本记录"
          scroll={{ x: 'max-content' }}
          columns={[
            { title: 'ID', dataIndex: 'id', width: 60 },
            {
              title: '任务',
              dataIndex: 'task_id',
              width: 150,
              render: (v: string) => <span className="ops-code">{v}</span>,
            },
            {
              title: '工具',
              key: 'tool',
              width: 220,
              render: (_: unknown, row: AuditActionRow) => (
                <span className="ops-code">
                  {row.server_id}:{row.tool_name}
                </span>
              ),
            },
            {
              title: '风险档',
              dataIndex: 'risk_level',
              width: 110,
              render: (v: string) => (
                <SemanticTag tone={riskTone(v)} variant="dot">
                  {v}
                </SemanticTag>
              ),
            },
            {
              title: '结局',
              dataIndex: 'status',
              width: 150,
              render: (v: string) => (
                <SemanticTag tone={actionTone(v)} variant="solid">
                  {v}
                </SemanticTag>
              ),
            },
            {
              title: '执行时间',
              dataIndex: 'executed_at',
              width: 150,
              render: (v: string | null) => fmtTime(v),
            },
            {
              title: '错误',
              dataIndex: 'error',
              width: 200,
              render: (v: string | null) => (
                <span className="ops-muted">{v ?? '—'}</span>
              ),
            },
            {
              title: '参数',
              dataIndex: 'args_json',
              render: (v: string) => (
                <span className="ops-muted ops-code">{shortJson(v)}</span>
              ),
            },
          ]}
      />
      <Pagination page={page} pageSize={pageSize} total={rows.length} onChange={(next, size) => { setPage(next); setPageSize(size) }} />
    </div>
  )
}

/** 执行后复核事件（ops.verification_events）。 */
export function VerificationsPanel() {
  const [rows, setRows] = useState<VerificationRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await listAuditVerifications({ limit: 100 })
      setRows(res.verifications)
    } catch (e: unknown) {
      setRows([])
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const visibleRows = useMemo(() => rows.slice((page - 1) * pageSize, page * pageSize), [rows, page, pageSize])
  const phase = fetchPhase({ loading, error, count: rows.length })

  return (
    <div className="workforce-obs-column" data-testid="audit-verifications-panel">
      <PageToolbar
        actions={<Button icon={<ReloadOutlined />} onClick={() => { setPage(1); void load() }}>
          刷新
        </Button>}
        filters={<span>共 {rows.length} 条</span>}
      />

      <DataTable<VerificationRow>
          rowKey="id"
          loading={loading}
          dataSource={visibleRows}
          pagination={false}
          error={phase === 'error' ? error : null}
          onRetry={() => void load()}
          emptyText="还没有执行后复核事件"
          scroll={{ x: 'max-content' }}
          columns={[
            { title: 'ID', dataIndex: 'id', width: 60 },
            {
              title: '任务',
              dataIndex: 'task_id',
              width: 150,
              render: (v: string) => <span className="ops-code">{v}</span>,
            },
            {
              title: '动作',
              dataIndex: 'action_id',
              width: 100,
              render: (v: string) => <span className="ops-code">{v}</span>,
            },
            {
              title: '判定',
              dataIndex: 'verdict',
              width: 120,
              render: (v: string) => (
                <StatusTag tone={VERDICT_TONE[String(v).toLowerCase()] ?? 'warning'}>
                  {v}
                </StatusTag>
              ),
            },
            {
              title: '期望',
              dataIndex: 'expected',
              width: 240,
              render: (v: Record<string, unknown>) => (
                <span className="ops-muted ops-code">{shortJson(v)}</span>
              ),
            },
            {
              title: '实际',
              dataIndex: 'actual',
              width: 240,
              render: (v: Record<string, unknown>) => (
                <span className="ops-muted ops-code">{shortJson(v)}</span>
              ),
            },
            {
              title: '时间',
              dataIndex: 'at',
              width: 150,
              render: (v: string) => fmtTime(v),
            },
          ]}
      />
      <Pagination page={page} pageSize={pageSize} total={rows.length} onChange={(next, size) => { setPage(next); setPageSize(size) }} />
    </div>
  )
}
