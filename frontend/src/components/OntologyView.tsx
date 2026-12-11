/**
 * ============================================================
 * OntologyView.tsx — 本体 · 主画布
 * ============================================================
 *
 * ⭐ 画布结构 (三层):
 *   ① **状态条** —— AO 接入状态 (永远 200: 「没配」「不可达」是**状态**不是错误)
 *   ② **页签** —— 「术语」/「数据源」
 *   ③ **术语页**: 表格 ⇄ 图谱 的切换 + 过滤条 + 术语表
 *
 * ⭐⭐ 过滤是**前端**做的, 而且必须**写在界面上**:
 *   AO 的列表端点有没有对应的过滤参数, 前端不能假装知道 ⇒
 *   界面上写明「按名称/描述过滤在前端做」, 免得用户以为这是服务端的检索能力。
 *
 * ⚠️ 「取不到」与「没有」必须分开 (fetchState 纪律):
 *   术语表取不到 ⇒ 明说「取不到」; 真的没有术语 ⇒ 才是「没有术语」。
 */

import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import { Button, Checkbox, Input, Segmented, Table, Tabs, Tag } from 'antd'
import { useDrawerStore } from '../stores/drawer'
import { useAuthStore, hasPermission } from '../stores/auth'
import {
  getOntologyStatus,
  listTerms,
  termIdOf,
  type OntologyStatus,
  type OntologyTerm,
} from '../api/ontology'
import { fetchPhase, countLabel } from './fetchState'
import FetchNotice from './FetchNotice'

/** ⭐ G6 很重 ⇒ 懒加载 (与 GraphDrawer 同一姿势)。 */
const OntologyGraph = lazy(() => import('./OntologyGraph'))

/** ⭐ 数据源页签也是懒的 (它会拉连接清单/快照/分区三份数据)。 */
const OntologyDataSource = lazy(() => import('./OntologyDataSource'))

/**
 * ⭐ 读权限码 —— 与后端 `require_permission("ontology:read")` 同口径。
 *
 * ⚠️ 系统角色里 admin / editor 带 `ontology:read`，**viewer 不带**
 *   (`backend/app/rbac.py`) ⇒ viewer 与没有该码的自定义角色会走到下面那条
 *   「没有读取权限」分支。界面上必须**明说**「没有读取权限」, 而不是发一堆
 *   注定 403 的请求再把 403 演成「取不到」。
 */
const READ = 'ontology:read'

type Panel = 'table' | 'graph'

export default function OntologyView() {
  const openDrawer = useDrawerStore((s) => s.open)
  const user = useAuthStore((s) => s.user)
  const canRead = hasPermission(user, READ)

  const [status, setStatus] = useState<OntologyStatus | null>(null)
  const [statusError, setStatusError] = useState<string | null>(null)
  const [statusLoading, setStatusLoading] = useState(true)

  const [terms, setTerms] = useState<OntologyTerm[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [termsError, setTermsError] = useState<string | null>(null)
  const [termsLoading, setTermsLoading] = useState(true)

  const [panel, setPanel] = useState<Panel>('table')
  const [keyword, setKeyword] = useState('')
  const [certifiedOnly, setCertifiedOnly] = useState(false)

  const loadStatus = useCallback(async () => {
    setStatusLoading(true)
    setStatusError(null)
    try {
      setStatus(await getOntologyStatus())
    } catch (e: any) {
      setStatusError(e?.message ?? '取不到本体接入状态')
    } finally {
      setStatusLoading(false)
    }
  }, [])

  const loadTerms = useCallback(async () => {
    setTermsLoading(true)
    setTermsError(null)
    try {
      const res = await listTerms()
      setTerms(Array.isArray(res?.terms) ? res.terms : [])
      // ⭐ 总数取**后端的 total** (不拿 rows.length 顶替 —— 那会让分页语义失真)
      setTotal(typeof res?.total === 'number' ? res.total : null)
    } catch (e: any) {
      setTermsError(e?.message ?? '取不到术语清单')
      setTerms([])
      setTotal(null)
    } finally {
      setTermsLoading(false)
    }
  }, [])

  useEffect(() => {
    // ⭐ 没有读权限 ⇒ **不发请求** (发了也只会 403, 界面只能演成「取不到」)
    if (!canRead) return
    void loadStatus()
    void loadTerms()
  }, [canRead, loadStatus, loadTerms])

  /** ⭐ 过滤在前端做 (口径只有这一处)。 */
  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    return terms.filter((t) => {
      if (certifiedOnly && t.name_certified !== true && t.description_certified !== true) {
        return false
      }
      if (!kw) return true
      const name = String(t.name ?? '').toLowerCase()
      const desc = String(t.description ?? '').toLowerCase()
      return name.includes(kw) || desc.includes(kw)
    })
  }, [terms, keyword, certifiedOnly])

  const statusPhase = fetchPhase({
    loading: statusLoading,
    error: statusError,
    count: status ? 1 : 0,
  })
  const termsPhase = fetchPhase({
    loading: termsLoading,
    error: termsError,
    count: terms.length,
  })

  /** ⭐ 打开详情抽屉 —— **必须稳定引用**: 它是 G6 画布 effect 的依赖,
   *   每次渲染都新建 ⇒ 图会被反复销毁重建。 */
  const openTermDetail = useCallback(
    (termId: string) => openDrawer('ontology-detail', { ontologyTermId: termId }),
    [openDrawer],
  )

  const columns = useMemo(
    () => [
      {
        title: '术语',
        key: 'name',
        render: (_: unknown, row: OntologyTerm) => row.name || termIdOf(row) || '—',
      },
      {
        title: '描述',
        key: 'description',
        render: (_: unknown, row: OntologyTerm) => row.description ?? '—',
      },
      {
        title: '认证',
        key: 'certified',
        render: (_: unknown, row: OntologyTerm) =>
          row.name_certified === true || row.description_certified === true ? (
            <Tag color="success">已认证</Tag>
          ) : (
            '—'
          ),
      },
      {
        title: '负责人',
        key: 'owner',
        render: (_: unknown, row: OntologyTerm) => row.owner_id ?? '—',
      },
      {
        title: '操作',
        key: 'ops',
        render: (_: unknown, row: OntologyTerm) => (
          <Button size="small" onClick={() => openTermDetail(termIdOf(row))}>
            详情
          </Button>
        ),
      },
    ],
    [openTermDetail],
  )

  const termsPanel = (
    <div className="ontology-terms">
      <div className="ontology-filters">
        <Segmented
          value={panel}
          onChange={(v) => setPanel(v as Panel)}
          options={[
            { value: 'table', label: '表格' },
            { value: 'graph', label: '图谱' },
          ]}
        />
        <Input
          size="small"
          placeholder="按名称或描述过滤"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          className="ontology-filter-input"
        />
        <label className="ontology-check">
          <Checkbox
            checked={certifiedOnly}
            onChange={(e) => setCertifiedOnly(e.target.checked)}
          />
          只看已认证
        </label>
        <Button size="small" onClick={() => void loadTerms()}>
          刷新
        </Button>
        {/* ⭐ 总数用 countLabel: 取不到 ⇒ 「?」; 还没取到 ⇒ 「—」; 0 也是真话 */}
        <span className="ontology-count" data-testid="ontology-terms-count">
          共 {countLabel({ count: total, phase: termsPhase })} 条术语
        </span>
      </div>

      {/* ⭐ 口径说明: 过滤在前端, 不假装是服务端检索 */}
      <p className="ontology-hint">按名称 / 描述的过滤在前端做。</p>

      {panel === 'table' ? (
        <Table
          size="small"
          rowKey={(row: OntologyTerm, index?: number) => termIdOf(row) || String(index ?? 0)}
          columns={columns}
          dataSource={filtered}
          pagination={false}
          locale={{
            emptyText: (
              <FetchNotice
                phase={termsPhase}
                error={termsError}
                emptyText="还没有术语。"
                onRetry={() => void loadTerms()}
              />
            ),
          }}
        />
      ) : (
        <Suspense fallback={<div className="ontology-graph-loading">图谱加载中…</div>}>
          <OntologyGraph mode="semantic" onSelect={openTermDetail} />
        </Suspense>
      )}
    </div>
  )

  return (
    <div className="ontology-view">
      {/* ⭐ 没有读权限 ⇒ 明说「没有权限」, 而不是发一堆注定 403 的请求 */}
      {!canRead ? (
        <div className="ontology-panel" data-testid="ontology-no-permission">
          当前账号没有本体读取权限（{READ}）。
        </div>
      ) : (
        <>
          {/* ---------- 状态条 ---------- */}
          <div className="ontology-status-bar" data-testid="ontology-status-bar">
            {statusPhase === 'error' ? (
              <FetchNotice
                phase={statusPhase}
                error={statusError}
                onRetry={() => void loadStatus()}
                compact
              />
            ) : null}
            {statusPhase === 'ready' && status ? (
              <>
                <Tag color={status.enabled ? 'processing' : 'default'}>
                  {status.enabled ? '包已声明本体' : '包未声明本体'}
                </Tag>
                <Tag color={status.reachable ? 'success' : 'warning'}>
                  {status.reachable ? 'AO 可达' : 'AO 不可达'}
                </Tag>
                <span className="ontology-muted">默认连接：{status.default_connection || '—'}</span>
                <span className="ontology-muted">领域包：{status.pack_id || '—'}</span>
                {/* ⭐ reason 是**后端给的真话** (如「AO 未配置」) ⇒ 原样显示 */}
                {status.reason ? (
                  <span className="ontology-muted" data-testid="ontology-status-reason">
                    {status.reason}
                  </span>
                ) : null}
              </>
            ) : null}
          </div>

          <Tabs
            className="ontology-tabs"
            items={[
              { key: 'terms', label: '术语', children: termsPanel },
              {
                key: 'source',
                label: '数据源',
                children: (
                  <Suspense fallback={<div className="ontology-graph-loading">数据源加载中…</div>}>
                    <OntologyDataSource />
                  </Suspense>
                ),
              },
            ]}
          />
        </>
      )}
    </div>
  )
}
