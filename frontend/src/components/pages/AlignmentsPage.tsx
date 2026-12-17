/**
 * ============================================================
 * AlignmentsPage.tsx — 语义 · 对齐复核（置信度 / 人工复核）
 * ============================================================
 *
 * 对应后端 `POST /api/ontology/contract/alignments/{id}/review`
 * （`app/api/ontology_contract.py`；必须带 `base_version` 乐观并发）。
 *
 * ⭐ 闸门口径（L2 alignment.py）:
 *   `equivalent` 只有在 confidence >= 0.95 **且** review == approved 时才生效;
 *   低置信度 / 待复核的映射明确显示 「未生效」, 界面不替它作保。
 * ⭐ 复核是写操作（ontology:manage）—— 无权限只读, 不摆死按钮。
 */

import { useCallback, useEffect, useState } from 'react'
import { App as AntApp, Button, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import {
  ContractApiError,
  getContract,
  reviewAlignment,
  type ContractAlignment,
  type ContractBundle,
} from '../../api/ontologyContract'
import FetchNotice from '../FetchNotice'
import PageEmpty from '../PageEmpty'
import SemanticTag from '../SemanticTag'
import { fetchPhase } from '../fetchState'
import { useAuthStore } from '../../stores/auth'

const REVIEW_LABELS: Record<string, string> = {
  pending: '待复核',
  approved: '已批准',
  rejected: '已驳回',
}

const REVIEW_TONE: Record<string, string> = {
  approved: 'var(--success)',
  rejected: 'var(--danger)',
  pending: 'var(--warning)',
}

function errText(e: unknown): string {
  if (e instanceof ContractApiError) return e.message
  return e instanceof Error ? e.message : String(e)
}

const EQUIVALENT_MIN_CONFIDENCE = 0.95

export default function AlignmentsPage() {
  const { message } = AntApp.useApp()
  const canManage = useAuthStore((s) => !!s.user?.permissions?.includes('ontology:manage'))
  const [bundle, setBundle] = useState<ContractBundle | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setBundle(await getContract())
    } catch (e: unknown) {
      setBundle(null)
      setError(errText(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const review = async (id: string, decision: 'approved' | 'rejected') => {
    if (!bundle) return
    setBusyId(id)
    setActionError(null)
    try {
      const res = await reviewAlignment(id, decision, bundle.version)
      setBundle(res)
      message.success(`${id} 已${REVIEW_LABELS[decision]}`)
    } catch (e: unknown) {
      setActionError(errText(e))
    } finally {
      setBusyId(null)
    }
  }

  const phase = fetchPhase({ loading, error, count: bundle ? 1 : 0 })
  const alignments = bundle?.contract.alignments ?? []

  return (
    <div className="ops-page">
      <div className="ops-page-inner">
        <header className="ops-page-head">
          <div>
            <h2 className="ops-page-title">对齐复核</h2>
            <p className="ops-page-subtitle">
              同义 / 别名 / 转换 / 条件映射的置信度与人工复核。equivalent 仅在置信度 ≥ 0.95 且已批准时生效；口径冲突不得自动标等价。
            </p>
          </div>
          <div className="contract-actions">
            <Button size="small" icon={<ReloadOutlined />} onClick={() => void load()}>
              刷新
            </Button>
          </div>
        </header>

        {bundle && (
          <div className="ops-card">
            <div className="contract-meta">
              <span>
                当前版本 <span className="contract-meta-value">{String(bundle.version).slice(0, 12)}</span>
              </span>
              <span>共 {alignments.length} 条映射</span>
              {!canManage && <span>只读（需要 ontology:manage 才能复核）</span>}
            </div>
          </div>
        )}

        {actionError && (
          <div className="ops-card">
            <span className="contract-error-note">{actionError}</span>
          </div>
        )}

        <div className="ops-card">
          {phase !== 'ready' && phase !== 'loading' ? (
            <FetchNotice
              phase={phase}
              error={error}
              onRetry={() => void load()}
              emptyText={<PageEmpty size="panel" description="当前契约没有对齐映射" />}
            />
          ) : loading && !bundle ? (
            <div className="app-skeleton-bar" />
          ) : (
            <Table<ContractAlignment>
              size="small"
              rowKey="id"
              pagination={false}
              dataSource={alignments}
              loading={loading}
              locale={{
                emptyText: <PageEmpty size="panel" description="当前契约没有对齐映射" />,
              }}
              scroll={{ x: 'max-content' }}
              columns={[
                {
                  title: '映射 ID',
                  dataIndex: 'id',
                  width: 200,
                  render: (v: string) => <span className="ops-code">{v}</span>,
                },
                {
                  title: '来源 → 目标',
                  key: 'map',
                  render: (_: unknown, row: ContractAlignment) => (
                    <span className="ops-muted">
                      <span className="ops-code">{row.from}</span> → <span className="ops-code">{row.to}</span>
                    </span>
                  ),
                },
                {
                  title: '类型',
                  dataIndex: 'type',
                  width: 110,
                  render: (v: string) => (
                    <SemanticTag tone={v === 'equivalent' ? 'var(--brand-text)' : 'var(--text-tertiary)'} variant="dot">
                      {v}
                    </SemanticTag>
                  ),
                },
                {
                  title: '置信度',
                  dataIndex: 'confidence',
                  width: 120,
                  render: (v: number | undefined) => {
                    if (typeof v !== 'number') return '—'
                    const low = v < EQUIVALENT_MIN_CONFIDENCE
                    return (
                      <span className={low ? 'ops-muted' : 'ops-code'}>
                        {v.toFixed(3)}
                        {low ? ' · 低于 0.95' : ''}
                      </span>
                    )
                  },
                },
                {
                  title: '复核状态',
                  dataIndex: 'review',
                  width: 110,
                  render: (v: string | undefined) => {
                    const key = v ?? 'pending'
                    return (
                      <SemanticTag tone={REVIEW_TONE[key] ?? 'var(--text-tertiary)'} variant="solid">
                        {REVIEW_LABELS[key] ?? key}
                      </SemanticTag>
                    )
                  },
                },
                {
                  title: '条件 / 说明',
                  key: 'desc',
                  render: (_: unknown, row: ContractAlignment) => (
                    <span className="ops-muted">
                      {[row.condition, row.description].filter(Boolean).join(' — ') || '—'}
                    </span>
                  ),
                },
                {
                  title: '操作',
                  key: 'ops',
                  width: 160,
                  render: (_: unknown, row: ContractAlignment) => {
                    if (!canManage) return <span className="ops-muted">只读</span>
                    const busy = busyId === row.id
                    return (
                      <div className="contract-actions">
                        <Button
                          size="small"
                          type="primary"
                          loading={busy}
                          disabled={row.review === 'approved'}
                          onClick={() => void review(row.id, 'approved')}
                        >
                          批准
                        </Button>
                        <Button
                          size="small"
                          danger
                          loading={busy}
                          disabled={row.review === 'rejected'}
                          onClick={() => void review(row.id, 'rejected')}
                        >
                          驳回
                        </Button>
                      </div>
                    )
                  },
                },
              ]}
            />
          )}
        </div>
      </div>
    </div>
  )
}
