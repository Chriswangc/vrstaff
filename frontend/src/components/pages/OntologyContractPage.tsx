/**
 * ============================================================
 * OntologyContractPage.tsx — 语义 · 本体契约（对象 / 关系 / 约束 / 动作 / 状态）
 * ============================================================
 *
 * 对应后端 `app/api/ontology_contract.py`:
 *   · GET /api/ontology/contract  读取当前契约 + 版本哈希 + YAML 原文
 *   · PUT /api/ontology/contract  以 base_version 乐观并发保存修订
 *
 * ⭐ 契约是**运行期唯一真相源**（L2）。本页只做浏览 + 修订保存;
 *   对齐复核在 AlignmentsPage、AO 初稿导入在 DraftImportPage。
 *   ⚠️ 保存失败（422 字段校验 / 409 版本冲突）原样显示后端 `hint`/`errors`,
 *      不吞错、不降级。
 */

import { useCallback, useEffect, useState } from 'react'
import { App as AntApp, Button, Input, Tabs } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import {
  ContractApiError,
  getContract,
  saveContract,
  type ContractAction,
  type ContractAlignment,
  type ContractBundle,
  type ContractConstraint,
  type ContractInterlock,
  type ContractObject,
  type ContractRelation,
  type ContractStateMachine,
} from '../../api/ontologyContract'
import FetchNotice from '../FetchNotice'
import PageEmpty from '../PageEmpty'
import SemanticTag from '../SemanticTag'
import { AppPageHeader, DataTable, PageContainer, Panel, StatusTag } from '../ui'
import { fetchPhase } from '../fetchState'
import { riskTone } from '../../theme/semantic'
import { useAuthStore } from '../../stores/auth'

function errText(e: unknown): string {
  if (e instanceof ContractApiError) return e.message
  return e instanceof Error ? e.message : String(e)
}

export default function OntologyContractPage() {
  const { message } = AntApp.useApp()
  const canManage = useAuthStore((s) => !!s.user?.permissions?.includes('ontology:manage'))
  const [bundle, setBundle] = useState<ContractBundle | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [yamlDraft, setYamlDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const b = await getContract()
      setBundle(b)
      setYamlDraft(b.yaml)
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

  const save = async () => {
    if (!bundle) return
    setSaving(true)
    setSaveError(null)
    try {
      const res = await saveContract(bundle.version, yamlDraft)
      setBundle(res)
      setYamlDraft(res.yaml)
      message.success(`契约已保存，版本 ${String(res.version).slice(0, 12)}`)
    } catch (e: unknown) {
      setSaveError(errText(e))
    } finally {
      setSaving(false)
    }
  }

  const phase = fetchPhase({ loading, error, count: bundle ? 1 : 0 })
  const contract = bundle?.contract
  const objects = contract?.objects ?? []
  const relations = contract?.relations ?? []
  const constraints = contract?.constraints ?? []
  const actions = contract?.actions ?? []
  const states = contract?.states ?? {}
  const interlocks = contract?.interlocks ?? []
  const alignments = contract?.alignments ?? []

  return (
    <PageContainer>
      <AppPageHeader
        title="本体契约 · 对象与约束"
        description="L2 运行期契约：对象 / 关系 / 约束 / 动作 / 状态机 / 联锁。任何引用不一致都会被拒绝加载，不降级。"
        actions={
          <Button icon={<ReloadOutlined />} onClick={() => void load()}>
            刷新
          </Button>
        }
      />

        {phase !== 'ready' && phase !== 'loading' ? (
          <Panel>
            <FetchNotice
              phase={phase}
              error={error}
              onRetry={() => void load()}
              emptyText={<PageEmpty size="panel" description="当前包还没有本体契约" />}
            />
          </Panel>
        ) : null}

        {loading && !bundle && <div className="app-skeleton-bar" />}

        {bundle && contract && (
          <>
            <Panel>
              <div className="contract-meta">
                <span>
                  版本 <span className="contract-meta-value">{String(bundle.version).slice(0, 12)}</span>
                </span>
                <span>
                  路径 <span className="contract-meta-value">{bundle.path}</span>
                </span>
                <span>
                  对象 {objects.length} · 关系 {relations.length} · 约束 {constraints.length} · 动作{' '}
                  {actions.length} · 状态机 {Object.keys(states).length} · 联锁 {interlocks.length} ·
                  对齐 {alignments.length}
                </span>
              </div>
            </Panel>

            <Panel>
              <Tabs
                items={[
                  {
                    key: 'objects',
                    label: `对象 (${objects.length})`,
                    children: (
                      <DataTable<ContractObject>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={objects}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 150, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '标签', dataIndex: 'label', width: 120 },
                          {
                            title: '身份键',
                            dataIndex: 'identity',
                            width: 130,
                            render: (v: string[] | string | undefined) =>
                              Array.isArray(v) ? v.join(', ') : v || '—',
                          },
                          {
                            title: '属性',
                            dataIndex: 'attributes',
                            width: 80,
                            render: (v: ContractObject['attributes']) => (v ?? []).length,
                          },
                          {
                            title: '属性列表',
                            dataIndex: 'attributes',
                            key: 'attrs',
                            render: (v: ContractObject['attributes']) => (
                              <span className="ops-muted">
                                {(v ?? []).map((a) => a.id).join('、') || '—'}
                              </span>
                            ),
                          },
                          { title: '说明', dataIndex: 'description' },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'relations',
                    label: `关系 (${relations.length})`,
                    children: (
                      <DataTable<ContractRelation>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={relations}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 160, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '起点', dataIndex: 'from', width: 140 },
                          { title: '终点', dataIndex: 'to', width: 140 },
                          { title: '标签', dataIndex: 'label', width: 120 },
                          { title: '说明', dataIndex: 'description' },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'constraints',
                    label: `约束 (${constraints.length})`,
                    children: (
                      <DataTable<ContractConstraint>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={constraints}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 170, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '作用域', dataIndex: 'scope', width: 100 },
                          { title: '条件', dataIndex: 'when', width: 220, render: (v: string) => <span className="ops-code">{v}</span> },
                          {
                            title: '严重级别',
                            dataIndex: 'severity',
                            width: 120,
                            render: (v: string) => (
                              <StatusTag tone={v === 'stop' ? 'danger' : v === 'block_action' ? 'warning' : 'default'}>
                                {v}
                              </StatusTag>
                            ),
                          },
                          {
                            title: '动作效果',
                            dataIndex: 'effect',
                            width: 220,
                            render: (v: ContractConstraint['effect']) => (
                              <span className="ops-muted">
                                {typeof v === 'string'
                                  ? v
                                  : `禁止 ${(v?.forbid_actions ?? []).join('、') || '—'}${
                                      v?.require_actions?.length
                                        ? `；要求 ${v.require_actions.join('、')}`
                                        : ''
                                    }`}
                              </span>
                            ),
                          },
                          { title: '文案', dataIndex: 'message' },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'actions',
                    label: `动作 (${actions.length})`,
                    children: (
                      <DataTable<ContractAction>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={actions}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 150, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '标签', dataIndex: 'label', width: 120 },
                          {
                            title: '风险档',
                            dataIndex: 'risk',
                            width: 110,
                            render: (v: string) => (
                              <SemanticTag tone={riskTone(v)} variant="dot">
                                {v}
                              </SemanticTag>
                            ),
                          },
                          { title: '审批', dataIndex: 'approval', width: 90 },
                          { title: '工具', dataIndex: 'tool', width: 200, render: (v: string) => <span className="ops-code">{v}</span> },
                          {
                            title: '前置条件',
                            dataIndex: 'preconditions',
                            render: (v: ContractAction['preconditions']) =>
                              (v ?? [])
                                .map((p) =>
                                  typeof p === 'string' ? p : `state_in(${(p.state_in ?? []).join('/')})`,
                                )
                                .join('；') || '—',
                          },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'states',
                    label: `状态机 (${Object.keys(states).length})`,
                    children: Object.keys(states).length === 0 ? (
                      <PageEmpty size="panel" description="契约没有声明状态机" />
                    ) : (
                      <DataTable<{ id: string; sm: ContractStateMachine }>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={Object.entries(states).map(([id, sm]) => ({ id, sm }))}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 130, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '初始态', dataIndex: ['sm', 'initial'], width: 110 },
                          {
                            title: '状态',
                            dataIndex: ['sm', 'states'],
                            width: 260,
                            render: (v: string[] | undefined) => (
                              <span className="ops-muted">{(v ?? []).join(' · ') || '—'}</span>
                            ),
                          },
                          {
                            title: '迁移',
                            dataIndex: ['sm', 'transitions'],
                            render: (v: ContractStateMachine['transitions']) => (
                              <span className="ops-muted">
                                {(v ?? [])
                                  .map(
                                    (t) =>
                                      `${t.from}→${t.to}${t.via?.length ? ` [${t.via.join(',')}]` : ''}`,
                                  )
                                  .join('；') || '—'}
                              </span>
                            ),
                          },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'interlocks',
                    label: `联锁 (${interlocks.length})`,
                    children: (
                      <DataTable<ContractInterlock>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={interlocks}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 190, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '作用域', dataIndex: 'scope', width: 100 },
                          { title: '条件', dataIndex: 'when', width: 220, render: (v: string) => <span className="ops-code">{v}</span> },
                          {
                            title: '禁止动作',
                            dataIndex: 'forbid_actions',
                            width: 240,
                            render: (v: string[]) => <span className="ops-muted">{(v ?? []).join('、') || '—'}</span>,
                          },
                          { title: '文案', dataIndex: 'message' },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'alignments',
                    label: `对齐 (${alignments.length})`,
                    children: (
                      <DataTable<ContractAlignment>
                        size="small"
                        rowKey="id"
                        pagination={false}
                        dataSource={alignments}
                        emptyText="—"
                        scroll={{ x: 'max-content' }}
                        columns={[
                          { title: 'ID', dataIndex: 'id', width: 190, render: (v: string) => <span className="ops-code">{v}</span> },
                          { title: '类型', dataIndex: 'type', width: 110 },
                          {
                            title: '置信度',
                            dataIndex: 'confidence',
                            width: 90,
                            render: (v: number | undefined) => (typeof v === 'number' ? v.toFixed(3) : '—'),
                          },
                          {
                            title: '复核',
                            dataIndex: 'review',
                            width: 100,
                            render: (v: string | undefined) => (
                              <StatusTag tone={v === 'approved' ? 'success' : v === 'rejected' ? 'danger' : 'warning'}>
                                {v ?? 'pending'}
                              </StatusTag>
                            ),
                          },
                          {
                            title: '映射',
                            key: 'map',
                            render: (_: unknown, row: ContractAlignment) => (
                              <span className="ops-muted">
                                <span className="ops-code">{row.from}</span> → <span className="ops-code">{row.to}</span>
                              </span>
                            ),
                          },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'yaml',
                    label: 'YAML 修订',
                    children: (
                      <div className="device-detail-section">
                        <Input.TextArea
                          value={yamlDraft}
                          onChange={(e) => setYamlDraft(e.target.value)}
                          rows={18}
                          spellCheck={false}
                          disabled={!canManage}
                          aria-label="本体契约 YAML"
                        />
                        <div className="contract-actions">
                          <Button
                            type="primary"
                            size="small"
                            loading={saving}
                            disabled={!canManage || !bundle || yamlDraft === bundle.yaml}
                            onClick={() => void save()}
                          >
                            保存修订
                          </Button>
                          {!canManage && (
                            <span className="ops-muted">只读：需要 ontology:manage 权限才能保存</span>
                          )}
                          {saveError && <span className="contract-error-note">{saveError}</span>}
                        </div>
                      </div>
                    ),
                  },
                ]}
              />
            </Panel>
          </>
        )}
    </PageContainer>
  )
}
