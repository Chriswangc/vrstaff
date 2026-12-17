/**
 * ============================================================
 * MechanismPage.tsx — 语义 · 机理规则（阈值 / 公式 / 故障树）
 * ============================================================
 *
 * 对应后端 GET /api/mechanism（`app/api/operations.py`）。
 *
 * ⭐ 「未配置」与「没有规则」分开:
 *   包未声明 `knowledge.mechanism` ⇒ 后端 `configured: false`
 *   ⇒ 页面明确说「当前包未配置机理规则」, 而不是一张空表冒充"没有规则"。
 *   文件解析失败 ⇒ 422 ⇒ FetchNotice（取不到）+ 后端错误原文。
 */

import { useCallback, useEffect, useState } from 'react'
import { Button, Table, Tabs } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import {
  getMechanism,
  type FaultTree,
  type MechanismResponse,
  type MechanismRule,
} from '../../api/operations'
import FetchNotice from '../FetchNotice'
import PageEmpty from '../PageEmpty'
import SemanticTag from '../SemanticTag'
import { fetchPhase } from '../fetchState'

const SEVERITY_TONE: Record<string, string> = {
  stop: 'var(--danger)',
  block_action: 'var(--warning)',
  warn: 'var(--text-tertiary)',
  critical: 'var(--danger)',
  major: 'var(--warning)',
  minor: 'var(--text-tertiary)',
}

function ruleExpression(rule: MechanismRule): string {
  if (rule.kind === 'threshold') {
    return `${rule.input} ${rule.op} ${rule.value}${rule.unit ? ` ${rule.unit}` : ''}`
  }
  return rule.expr
}

function ruleDetail(rule: MechanismRule): string {
  if (rule.kind === 'threshold') return rule.message
  const inputs = rule.inputs
    .map((i) => `${i.name}:${i.type}${i.unit ? `(${i.unit})` : ''}`)
    .join('、')
  const thresholds = rule.thresholds
    .map((t) => `${t.op} ${t.value} → ${t.severity}（${t.message}）`)
    .join('；')
  return `${rule.description}${inputs ? ` · 输入 ${inputs}` : ''}${thresholds ? ` · 阈值 ${thresholds}` : ''}`
}

export default function MechanismPage() {
  const [data, setData] = useState<MechanismResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await getMechanism())
    } catch (e: unknown) {
      setData(null)
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const phase = fetchPhase({ loading, error, count: data ? 1 : 0 })
  const mechanisms = data?.mechanisms ?? []
  const faultTrees = data?.fault_trees ?? []

  return (
    <div className="ops-page">
      <div className="ops-page-inner">
        <header className="ops-page-head">
          <div>
            <h2 className="ops-page-title">机理规则</h2>
            <p className="ops-page-subtitle">
              确定性求值的阈值 / 公式与故障树（mechanism.yaml）。判定可复算、可回溯证据编号。
            </p>
          </div>
          <div className="contract-actions">
            <Button size="small" icon={<ReloadOutlined />} onClick={() => void load()}>
              刷新
            </Button>
          </div>
        </header>

        {phase !== 'ready' && phase !== 'loading' ? (
          <div className="ops-card">
            <FetchNotice
              phase={phase}
              error={error}
              onRetry={() => void load()}
              emptyText={<PageEmpty size="page" description="当前领域包未配置机理规则" />}
            />
          </div>
        ) : null}

        {loading && !data && <div className="app-skeleton-bar" />}

        {data && !data.configured && (
          <div className="ops-card">
            <PageEmpty size="page" description="当前领域包未配置机理规则（knowledge.mechanism 为空）" />
          </div>
        )}

        {data && data.configured && (
          <>
            <div className="ops-card">
              <div className="contract-meta">
                <span>
                  版本 <span className="contract-meta-value">{data.version ?? '—'}</span>
                </span>
                <span>
                  路径 <span className="contract-meta-value">{data.path}</span>
                </span>
                <span>
                  机理 {mechanisms.length} 条 · 故障树 {faultTrees.length} 棵
                </span>
              </div>
            </div>

            <div className="ops-card">
              <Tabs
                items={[
                  {
                    key: 'rules',
                    label: `阈值与公式 (${mechanisms.length})`,
                    children:
                      mechanisms.length === 0 ? (
                        <PageEmpty size="panel" description="机理文件没有声明规则" />
                      ) : (
                        <Table<MechanismRule>
                          size="small"
                          rowKey="id"
                          pagination={false}
                          dataSource={mechanisms}
                          locale={{ emptyText: '—' }}
                          scroll={{ x: 'max-content' }}
                          columns={[
                            {
                              title: '规则',
                              key: 'rule',
                              width: 220,
                              render: (_: unknown, row: MechanismRule) => (
                                <div>
                                  <span className="ops-code">{row.id}</span>
                                  <div className="ops-muted">{row.label}</div>
                                </div>
                              ),
                            },
                            {
                              title: '类型',
                              dataIndex: 'kind',
                              width: 90,
                              render: (v: string) => (
                                <SemanticTag tone="var(--brand-text)" variant="dot">
                                  {v}
                                </SemanticTag>
                              ),
                            },
                            {
                              title: '定义',
                              key: 'expr',
                              width: 240,
                              render: (_: unknown, row: MechanismRule) => (
                                <span className="ops-code">{ruleExpression(row)}</span>
                              ),
                            },
                            {
                              title: '级别',
                              key: 'severity',
                              width: 110,
                              render: (_: unknown, row: MechanismRule) => {
                                const sev =
                                  row.kind === 'threshold'
                                    ? row.severity
                                    : row.thresholds.map((t) => t.severity).join('/') || '—'
                                return (
                                  <SemanticTag tone={SEVERITY_TONE[sev] ?? 'var(--text-tertiary)'} variant="dot">
                                    {sev}
                                  </SemanticTag>
                                )
                              },
                            },
                            {
                              title: '说明',
                              key: 'detail',
                              render: (_: unknown, row: MechanismRule) => (
                                <span className="ops-muted">{ruleDetail(row)}</span>
                              ),
                            },
                            {
                              title: '证据',
                              dataIndex: 'evidence',
                              width: 180,
                              render: (v: string) => <span className="ops-muted">{v}</span>,
                            },
                          ]}
                        />
                      ),
                  },
                  {
                    key: 'fault-trees',
                    label: `故障树 (${faultTrees.length})`,
                    children:
                      faultTrees.length === 0 ? (
                        <PageEmpty size="panel" description="机理文件没有声明故障树" />
                      ) : (
                        <div className="device-series-list">
                          {faultTrees.map((tree: FaultTree) => (
                            <div key={tree.id} className="ops-card">
                              <div className="contract-section-title">
                                {tree.label}{' '}
                                <span className="ops-muted ops-code">{tree.id}</span>
                              </div>
                              <p className="ops-muted">症状：{tree.symptom}</p>
                              {tree.keywords?.length ? (
                                <p className="ops-muted">关键词：{tree.keywords.join('、')}</p>
                              ) : null}
                              <div className="contract-section-title">可能原因</div>
                              <ul>
                                {tree.causes.map((c) => (
                                  <li key={c.name}>
                                    <span className="ops-code">{c.name}</span> — {c.description}{' '}
                                    <span className="ops-muted">（{c.evidence}）</span>
                                  </li>
                                ))}
                              </ul>
                              {tree.evidence_required?.length ? (
                                <p className="ops-muted">
                                  要求证据：{tree.evidence_required.join('、')}
                                </p>
                              ) : null}
                              {tree.actions?.length ? (
                                <p className="ops-muted">建议处置：{tree.actions.join('；')}</p>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      ),
                  },
                ]}
              />
            </div>
          </>
        )}
      </div>
    </div>
  )
}
