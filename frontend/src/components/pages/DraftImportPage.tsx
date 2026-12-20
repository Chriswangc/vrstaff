/**
 * ============================================================
 * DraftImportPage.tsx — 语义 · AO 离线初稿导入（草案 + diff）
 * ============================================================
 *
 * 对应后端 `POST /api/ontology/draft-import`。
 *
 * ⭐ 三条纪律:
 *   1. **只产草案，不覆盖正式契约**: 页面只展示 draft_yaml + diff + 上游限制,
 *      正式修改仍由人在本体契约页走 PUT。
 *   2. **不自动触发**: 初稿导入会去连 AO 离线接口（503 未配置 / 502 上游错误）,
 *      因此只在用户点按钮时发请求。
 *   3. 错误原文 + 状态码（hint / endpoint / upstream_status）原样显示,
 *      不把「AO 没配置」说成「没有候选」。
 */

import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { App as AntApp, Button, Table } from 'antd'
import { ImportOutlined } from '@ant-design/icons'
import {
  ContractApiError,
  draftImport,
  getContract,
  type DraftDiffEntry,
  type DraftImportResult,
} from '../../api/ontologyContract'
import CodePane from '../CodePane'
import PageEmpty from '../PageEmpty'
import SemanticTag from '../SemanticTag'
import { useAuthStore } from '../../stores/auth'
import { viewPath } from '../../views'

const CHANGE_TONE: Record<string, string> = {
  added: 'var(--success)',
  removed: 'var(--danger)',
  changed: 'var(--warning)',
}

const ERROR_LABEL: Record<string, string> = {
  ontology_not_configured: 'AO 未配置',
  ontology_upstream_error: 'AO 上游错误',
  ontology_upstream_invalid_response: 'AO 响应不合法',
  ontology_draft_import_failed: '初稿导入失败',
  version_conflict: '版本冲突',
}

function errText(e: unknown): string {
  if (e instanceof ContractApiError) {
    const code = e.body.error ? `${ERROR_LABEL[e.body.error] ?? e.body.error}（${e.status}）` : `${e.status}`
    const extra = [
      e.body.upstream_status ? `上游状态 ${e.body.upstream_status}` : '',
      e.body.endpoint ? `端点 ${e.body.endpoint}` : '',
    ]
      .filter(Boolean)
      .join(' · ')
    return [code, e.message, extra].filter(Boolean).join(' — ')
  }
  return e instanceof Error ? e.message : String(e)
}

export default function DraftImportPage() {
  const { message } = AntApp.useApp()
  const canManage = useAuthStore((s) => !!s.user?.permissions?.includes('ontology:manage'))
  const navigate = useNavigate()
  const [baseVersion, setBaseVersion] = useState<string | null>(null)
  const [result, setResult] = useState<DraftImportResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadVersion = useCallback(async () => {
    try {
      const b = await getContract()
      setBaseVersion(b.version)
    } catch {
      // 读不到版本不阻塞导入入口: 后端不带 base_version 时不做乐观并发比对
      setBaseVersion(null)
    }
  }, [])

  useEffect(() => {
    void loadVersion()
  }, [loadVersion])

  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      const res = await draftImport({ baseVersion: baseVersion ?? undefined })
      setResult(res)
      message.success(`草案已生成（${res.draft_id ?? 'draft'}）`)
    } catch (e: unknown) {
      setResult(null)
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }

  const diff: DraftDiffEntry[] = Array.isArray(result?.diff) ? result!.diff! : []
  const lines = (result?.draft_yaml ?? '').split('\n')

  return (
    <div className="ops-page">
      <div className="ops-page-inner">
        <header className="ops-page-head">
          <div>
            <h2 className="ops-page-title">AO 离线初稿导入</h2>
            <p className="ops-page-subtitle">
              调用 AO 离线接口生成契约草案与结构 diff（只落草案文件，不覆盖正式契约）。人工审阅后再到本体契约页保存。
            </p>
          </div>
          <div className="contract-actions">
            <Button
              type="primary"
              size="small"
              icon={<ImportOutlined />}
              loading={busy}
              disabled={!canManage}
              onClick={() => void run()}
            >
              发起初稿导入
            </Button>
          </div>
        </header>

        <div className="ops-card">
          <div className="contract-meta">
            <span>
              当前契约版本{' '}
              <span className="contract-meta-value">
                {baseVersion ? baseVersion.slice(0, 12) : '未读取'}
              </span>
            </span>
            {!canManage && <span>只读：需要 ontology:manage 权限才能发起导入</span>}
          </div>
        </div>

        {error && (
          <div className="ops-card">
            <span className="contract-error-note" data-testid="draft-import-error">
              {error}
            </span>
          </div>
        )}

        {!result && !error && !busy && (
          <div className="ops-card">
            <PageEmpty
              size="page"
              description="点击右上角「发起初稿导入」生成 AO 草案与 diff（不会自动调用 AO）"
            />
          </div>
        )}

        {result && (
          <>
            <div className="ops-card">
              <div className="contract-meta">
                <span>
                  草案 <span className="contract-meta-value">{result.draft_id ?? '—'}</span>
                </span>
                <span>
                  基准版本 <span className="contract-meta-value">{result.base_version ?? '—'}</span>
                </span>
                <span>
                  差异 <span className="contract-meta-value">{diff.length}</span> 项
                </span>
                {result.saved_to && (
                  <span>
                    草案文件 <span className="contract-meta-value">{result.saved_to}</span>
                  </span>
                )}
              </div>
              <div className="contract-actions">
                <Button
                  size="small"
                  onClick={() => navigate(viewPath('ontology'))}
                  data-testid="draft-open-contract"
                >
                  去本体契约页修订
                </Button>
              </div>
            </div>

            <div className="ops-card">
              <div className="contract-section-title">结构差异</div>
              {diff.length === 0 ? (
                <span className="ops-muted">草案与当前契约没有结构差异</span>
              ) : (
                <Table<DraftDiffEntry>
                  size="small"
                  rowKey={(r) => `${r.section}:${r.id}:${r.change}`}
                  pagination={false}
                  dataSource={diff}
                  locale={{ emptyText: '—' }}
                  scroll={{ x: 'max-content' }}
                  columns={[
                    { title: '分区', dataIndex: 'section', width: 120 },
                    { title: 'ID', dataIndex: 'id', width: 220, render: (v: string) => <span className="ops-code">{v}</span> },
                    {
                      title: '变化',
                      dataIndex: 'change',
                      width: 100,
                      render: (v: string) => (
                        <SemanticTag tone={CHANGE_TONE[v] ?? 'var(--text-tertiary)'} variant="dot">
                          {v}
                        </SemanticTag>
                      ),
                    },
                    {
                      title: '字段',
                      dataIndex: 'fields',
                      render: (v: string[] | undefined) => (
                        <span className="ops-muted">{(v ?? []).join('、') || '—'}</span>
                      ),
                    },
                  ]}
                />
              )}
            </div>

            {result.warnings && result.warnings.length > 0 && (
              <div className="ops-card">
                <div className="contract-section-title">提示</div>
                <ul>
                  {result.warnings.map((w, i) => (
                    <li key={i} className="ops-muted">{w}</li>
                  ))}
                </ul>
              </div>
            )}

            {result.limitations && result.limitations.length > 0 && (
              <div className="ops-card">
                <div className="contract-section-title">AO 上游限制（随草案返回，不假装解决）</div>
                <ul>
                  {result.limitations.map((w, i) => (
                    <li key={i} className="ops-muted">{w}</li>
                  ))}
                </ul>
              </div>
            )}

            <CodePane title="draft.yaml" lines={lines} maxHeight={360} />
          </>
        )}
      </div>
    </div>
  )
}
