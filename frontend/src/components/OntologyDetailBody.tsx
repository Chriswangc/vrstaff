/**
 * ============================================================
 * OntologyDetailBody.tsx — 本体详情抽屉的**正文**
 * ============================================================
 *
 * ⭐⭐ 本组件**只出正文, 不带抽屉外壳**:
 *   外壳归 `AppDrawer.tsx` (全仓唯一的 `<Drawer>`)。在这里再套一层
 *   就是嵌套抽屉 (内容跑到 portal 里, 外层看起来是空的) ——
 *   见 OfficeEmployeeDetailBody 的同款注释。
 *
 * ⭐ 内容: 术语概览 / 可编辑字段 / 列属性 / SQL 属性 / 关联表。
 *
 * ⚠️⚠️ **没有 synonyms 字段**:
 *   AO 的 `PATCH /api/terms/{id}` 只接受 name / description / name_certified /
 *   description_certified / owner_id —— 多传一个 synonyms, AO 会 422。
 *   ⇒ 术语编辑区**不许**出现同义词输入框 (界面上摆一个存不下的字段 = 骗人)。
 *
 * ⭐⭐ SQL 属性的「按术语筛选」是**前端**做的:
 *   AO 的列表端点 `GET /api/sql-attributes` **没有 term 过滤参数** ⇒
 *   前端拿全量再按每行的 `term_id` 过滤 ⇒ 这件事**必须写在界面上**
 *   (不然用户以为这是后端的筛选能力)。
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Button, Checkbox, Input, Table, Tag } from 'antd'
import { useAuthStore, hasPermission } from '../stores/auth'
import {
  createSqlAttribute,
  deleteSqlAttribute,
  getTerm,
  getTermDetails,
  listSqlAttributes,
  listTermColumnAttributes,
  patchColumnAttribute,
  patchTerm,
  recordId,
  sqlAttributesOf,
  termIdOf,
  updateSqlAttribute,
  type OntologyColumnAttribute,
  type OntologySqlAttribute,
  type OntologyTerm,
} from '../api/ontology'
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'

/** ⭐ 写权限码 —— 与后端 `require_permission("ontology:manage")` 同口径。 */
const MANAGE = 'ontology:manage'

/** ⭐ 读权限码 —— 与后端 `require_permission("ontology:read")` 同口径。 */
const READ = 'ontology:read'

/** 从 allSettled 的 reason 里取一句能显示的话。 */
function _msg(reason: unknown): string | null {
  const m = (reason as { message?: unknown } | null)?.message
  return typeof m === 'string' && m ? m : null
}

export interface OntologyDetailBodyProps {
  /** 看哪个术语。 */
  termId: string
}

/** SQL 属性的编辑草稿。 */
interface SqlDraft {
  name: string
  description: string
  expression: string
  term_id: string
  source: string
}

const EMPTY_SQL_DRAFT: SqlDraft = {
  name: '',
  description: '',
  expression: '',
  term_id: '',
  source: 'manual',
}

export default function OntologyDetailBody({ termId }: OntologyDetailBodyProps) {
  const user = useAuthStore((s) => s.user)
  const canManage = hasPermission(user, MANAGE)
  const canRead = hasPermission(user, READ)

  const [term, setTerm] = useState<OntologyTerm | null>(null)
  const [columns, setColumns] = useState<OntologyColumnAttribute[]>([])
  const [sqlAttributes, setSqlAttributes] = useState<OntologySqlAttribute[]>([])
  const [tables, setTables] = useState<unknown[]>([])
  const [error, setError] = useState<string | null>(null)
  /**
   * ⭐⭐ 三块子数据**各自**记失败 (2026-12-11 修):
   *   原来用 `Promise.all` —— 任一兄弟请求挂了 (AO 没配时 `sql-attributes` 就是 503)
   *   就把**整个抽屉**打成错误态, 连**已经取到的术语名**都不显示 ⇒ 用户看到的不是
   *   "SQL 属性取不到", 而是"这个术语打不开" —— 把局部故障演成了整体故障。
   *   与 `OntologyDataSource` 的分域纪律一致: 一块挂不许染掉另一块。
   */
  const [columnsError, setColumnsError] = useState<string | null>(null)
  const [sqlError, setSqlError] = useState<string | null>(null)
  const [tablesError, setTablesError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [note, setNote] = useState<string | null>(null)

  /** 术语编辑草稿 (只有可编辑的那几列 —— 没有 synonyms)。 */
  const [termDraft, setTermDraft] = useState({
    name: '',
    description: '',
    name_certified: false,
    description_certified: false,
    owner_id: '',
  })
  /** 正在编辑的列属性 id (空 = 没在编辑)。 */
  const [editingColumn, setEditingColumn] = useState<string | null>(null)
  const [columnDraft, setColumnDraft] = useState({ name: '', description: '' })
  /** 正在编辑的 SQL 属性 (空 = 没在编辑)。 */
  const [editingSql, setEditingSql] = useState<OntologySqlAttribute | null>(null)
  const [sqlDraft, setSqlDraft] = useState<SqlDraft>(EMPTY_SQL_DRAFT)
  /** 新建 SQL 属性的表单是否展开。 */
  const [creating, setCreating] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    setColumnsError(null)
    setSqlError(null)
    setTablesError(null)
    // ⭐ 四份数据**各自**结算 (allSettled): 一块挂不许把别的也吞掉。
    const [termR, colR, sqlR, detailR] = await Promise.allSettled([
      getTerm(termId),
      listTermColumnAttributes(termId),
      listSqlAttributes(),
      getTermDetails(termId),
    ])

    // —— 术语是主闸: 它挂了才算"这个抽屉打不开" ——
    if (termR.status === 'fulfilled') {
      const t = termR.value?.data ?? null
      setTerm(t)
      setTermDraft({
        name: t?.name ?? '',
        description: t?.description ?? '',
        name_certified: t?.name_certified === true,
        description_certified: t?.description_certified === true,
        owner_id: t?.owner_id ?? '',
      })
    } else {
      setTerm(null)
      setError(_msg(termR.reason) ?? '取不到这个术语')
    }

    // —— 三块子数据: 各自成功/失败 ——
    if (colR.status === 'fulfilled') {
      setColumns(colR.value?.data ?? [])
    } else {
      setColumns([])
      setColumnsError(_msg(colR.reason) ?? '取不到列属性')
    }

    if (sqlR.status === 'fulfilled') {
      // ⭐ 按 term_id 在**前端**过滤 (AO 的列表端点没有 term 过滤参数)
      setSqlAttributes(sqlAttributesOf(sqlR.value).filter((a) => a.term_id === termId))
    } else {
      setSqlAttributes([])
      setSqlError(_msg(sqlR.reason) ?? '取不到 SQL 属性')
    }

    if (detailR.status === 'fulfilled') {
      setTables(detailR.value?.data?.tables ?? [])
    } else {
      setTables([])
      setTablesError(_msg(detailR.reason) ?? '取不到关联表')
    }

    setLoading(false)
  }, [termId])

  useEffect(() => {
    // ⭐ 没有读权限 ⇒ 不发请求 (发了也只会 403)
    if (!canRead) return
    void load()
  }, [canRead, load])

  const phase = fetchPhase({
    loading,
    error,
    count: term ? 1 : 0,
  })

  const saveTerm = async () => {
    setNote(null)
    try {
      // ⚠️ 只传 AO 接受的那几列 —— 多传 synonyms 会被 AO 422
      await patchTerm(termId, {
        name: termDraft.name,
        description: termDraft.description,
        name_certified: termDraft.name_certified,
        description_certified: termDraft.description_certified,
        owner_id: termDraft.owner_id,
      })
      setNote('已保存术语')
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '保存术语失败')
    }
  }

  const saveColumn = async (attrId: string) => {
    setNote(null)
    try {
      await patchColumnAttribute(termId, attrId, {
        name: columnDraft.name,
        description: columnDraft.description,
      })
      setEditingColumn(null)
      setNote('已保存列属性')
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '保存列属性失败')
    }
  }

  const submitSql = async () => {
    setNote(null)
    try {
      if (editingSql) {
        await updateSqlAttribute(recordId(editingSql), {
          name: sqlDraft.name,
          description: sqlDraft.description,
          expression: sqlDraft.expression,
          term_id: sqlDraft.term_id,
          source: sqlDraft.source,
        })
        setEditingSql(null)
        setNote('已保存 SQL 属性')
      } else {
        await createSqlAttribute({
          name: sqlDraft.name,
          description: sqlDraft.description,
          expression: sqlDraft.expression,
          term_id: sqlDraft.term_id || termId,
          source: 'manual',
        })
        setCreating(false)
        setNote('已新建 SQL 属性')
      }
      setSqlDraft(EMPTY_SQL_DRAFT)
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '保存 SQL 属性失败')
    }
  }

  const removeSql = async (attrId: string) => {
    setNote(null)
    try {
      await deleteSqlAttribute(attrId)
      setNote('已删除 SQL 属性')
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '删除 SQL 属性失败')
    }
  }

  const columnColumns = useMemo(
    () => [
      {
        title: '列',
        key: 'name',
        render: (_: unknown, row: OntologyColumnAttribute) =>
          editingColumn === recordId(row) ? (
            <Input
              size="small"
              value={columnDraft.name}
              onChange={(e) => setColumnDraft((p) => ({ ...p, name: e.target.value }))}
            />
          ) : (
            (row.name ?? '—')
          ),
      },
      {
        title: '描述',
        key: 'description',
        render: (_: unknown, row: OntologyColumnAttribute) =>
          editingColumn === recordId(row) ? (
            <Input
              size="small"
              value={columnDraft.description}
              onChange={(e) => setColumnDraft((p) => ({ ...p, description: e.target.value }))}
            />
          ) : (
            (row.description ?? '—')
          ),
      },
      {
        title: '认证',
        key: 'certified',
        render: (_: unknown, row: OntologyColumnAttribute) =>
          row.certified === true ? <Tag color="success">已认证</Tag> : '—',
      },
      {
        title: '操作',
        key: 'ops',
        render: (_: unknown, row: OntologyColumnAttribute) =>
          canManage ? (
            <div className="ontology-row-actions">
              {editingColumn === recordId(row) ? (
                <>
                  <Button
                    size="small"
                    type="primary"
                    onClick={() => void saveColumn(recordId(row))}
                  >
                    保存
                  </Button>
                  <Button size="small" onClick={() => setEditingColumn(null)}>
                    取消
                  </Button>
                </>
              ) : (
                <Button
                  size="small"
                  onClick={() => {
                    setEditingColumn(recordId(row))
                    setColumnDraft({
                      name: row.name ?? '',
                      description: row.description ?? '',
                    })
                  }}
                >
                  编辑
                </Button>
              )}
            </div>
          ) : null,
      },
    ],
    [canManage, editingColumn, columnDraft],
  )

  const sqlColumns = useMemo(
    () => [
      { title: '名称', dataIndex: 'name', key: 'name' },
      { title: '描述', dataIndex: 'description', key: 'description' },
      {
        title: '表达式',
        key: 'expression',
        render: (_: unknown, row: OntologySqlAttribute) => (
          <span className="ontology-mono">{row.expression ?? '—'}</span>
        ),
      },
      {
        title: '操作',
        key: 'ops',
        render: (_: unknown, row: OntologySqlAttribute) =>
          canManage ? (
            <div className="ontology-row-actions">
              <Button
                size="small"
                onClick={() => {
                  setEditingSql(row)
                  setSqlDraft({
                    name: row.name ?? '',
                    description: row.description ?? '',
                    expression: row.expression ?? '',
                    term_id: row.term_id ?? termId,
                    source: row.source ?? 'manual',
                  })
                }}
              >
                编辑
              </Button>
              <Button
                size="small"
                danger
                onClick={() => void removeSql(recordId(row))}
              >
                删除
              </Button>
            </div>
          ) : null,
      },
    ],
    [canManage, termId],
  )

  return (
    <div className="ontology-detail">
      {/* ⭐ 没有读权限 ⇒ 只说「没有权限」, 不渲染那些「还没有列属性」的空态
          (没权限时那句话是**假话** —— 真相是"读不到")。 */}
      {!canRead ? (
        <div className="ontology-panel" data-testid="ontology-no-permission">
          当前账号没有本体读取权限（{READ}）。
        </div>
      ) : null}

      {phase === 'error' ? (
        <FetchNotice phase={phase} error={error} onRetry={() => void load()} />
      ) : null}

      {phase === 'ready' && term ? (
        <>
          <section className="ontology-panel">
            <header className="ontology-panel-head">术语</header>
            <div className="ontology-detail-name">{term.name ?? termIdOf(term) ?? termId}</div>
            {canManage ? (
              <div className="ontology-form">
                <Input
                  size="small"
                  placeholder="术语名"
                  value={termDraft.name}
                  onChange={(e) => setTermDraft((p) => ({ ...p, name: e.target.value }))}
                />
                <Input.TextArea
                  size="small"
                  rows={2}
                  placeholder="术语描述"
                  value={termDraft.description}
                  onChange={(e) => setTermDraft((p) => ({ ...p, description: e.target.value }))}
                />
                <Input
                  size="small"
                  placeholder="负责人 owner_id"
                  value={termDraft.owner_id}
                  onChange={(e) => setTermDraft((p) => ({ ...p, owner_id: e.target.value }))}
                />
                <label className="ontology-check">
                  <Checkbox
                    checked={termDraft.name_certified}
                    onChange={(e) =>
                      setTermDraft((p) => ({ ...p, name_certified: e.target.checked }))
                    }
                  />
                  名称已认证
                </label>
                <label className="ontology-check">
                  <Checkbox
                    checked={termDraft.description_certified}
                    onChange={(e) =>
                      setTermDraft((p) => ({ ...p, description_certified: e.target.checked }))
                    }
                  />
                  描述已认证
                </label>
                <Button size="small" type="primary" onClick={() => void saveTerm()}>
                  保存术语
                </Button>
              </div>
            ) : (
              <div className="ontology-detail-desc">{term.description ?? '—'}</div>
            )}
          </section>

          <section className="ontology-panel">
            <header className="ontology-panel-head">列属性</header>
            {columnsError ? (
              <FetchNotice phase="error" error={columnsError} onRetry={() => void load()} compact />
            ) : (
              <Table
                size="small"
                rowKey={(row: OntologyColumnAttribute, index?: number) =>
                  recordId(row) || String(index ?? 0)
                }
                columns={columnColumns}
                dataSource={columns}
                pagination={false}
                locale={{
                  emptyText: <FetchNotice phase="empty" emptyText="这个术语下还没有列属性。" />,
                }}
              />
            )}
          </section>

          <section className="ontology-panel">
            <header className="ontology-panel-head">SQL 属性</header>
            {/* ⭐ 口径说明必须**写出来**: 这不是后端的筛选能力 */}
            <p className="ontology-hint">
              AO 的列表端点没有术语过滤参数 ⇒ 按术语筛选在前端做。
            </p>
            {sqlError ? (
              <FetchNotice phase="error" error={sqlError} onRetry={() => void load()} compact />
            ) : (
              <Table
                size="small"
                rowKey={(row: OntologySqlAttribute, index?: number) =>
                  recordId(row) || String(index ?? 0)
                }
                columns={sqlColumns}
                dataSource={sqlAttributes}
                pagination={false}
                locale={{
                  emptyText: <FetchNotice phase="empty" emptyText="这个术语下还没有 SQL 属性。" />,
                }}
              />
            )}
            {canManage ? (
              <div className="ontology-form">
                {creating || editingSql ? (
                  <>
                    <Input
                      size="small"
                      placeholder="SQL 属性名"
                      value={sqlDraft.name}
                      onChange={(e) => setSqlDraft((p) => ({ ...p, name: e.target.value }))}
                    />
                    <Input
                      size="small"
                      placeholder="描述"
                      value={sqlDraft.description}
                      onChange={(e) => setSqlDraft((p) => ({ ...p, description: e.target.value }))}
                    />
                    <Input
                      size="small"
                      placeholder="SQL 表达式"
                      value={sqlDraft.expression}
                      onChange={(e) => setSqlDraft((p) => ({ ...p, expression: e.target.value }))}
                    />
                    <div className="ontology-row-actions">
                      <Button size="small" type="primary" onClick={() => void submitSql()}>
                        保存
                      </Button>
                      <Button
                        size="small"
                        onClick={() => {
                          setCreating(false)
                          setEditingSql(null)
                          setSqlDraft(EMPTY_SQL_DRAFT)
                        }}
                      >
                        取消
                      </Button>
                    </div>
                  </>
                ) : (
                  <Button size="small" onClick={() => setCreating(true)}>
                    新建 SQL 属性
                  </Button>
                )}
              </div>
            ) : null}
          </section>

          <section className="ontology-panel">
            <header className="ontology-panel-head">关联表</header>
            {tablesError ? (
              <FetchNotice phase="error" error={tablesError} onRetry={() => void load()} compact />
            ) : tables.length === 0 ? (
              <FetchNotice phase="empty" emptyText="这个术语还没有关联表。" />
            ) : (
              <ul className="ontology-table-list">
                {tables.map((t, i) => (
                  <li key={i} className="ontology-table-item">
                    {JSON.stringify(t)}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      ) : null}

      {note ? (
        <div className="ontology-note" data-testid="ontology-note">
          {note}
        </div>
      ) : null}
    </div>
  )
}
