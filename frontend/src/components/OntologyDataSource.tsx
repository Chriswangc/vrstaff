/**
 * ============================================================
 * OntologyDataSource.tsx — 本体 · 数据源页签
 * ============================================================
 *
 * ⭐ 作用: 本体侧的**数据来源** —— 连了哪些库、语义编译跑到哪一步、
 *   本地有哪些快照、AO 的分区怎么划。
 *
 * ⭐⭐ 三条硬纪律 (本文件是它们的落点):
 *   1. **凭据不回显**: AO 已经在连接清单里剥掉了密码 ⇒ 本文件**不提供**
 *      "显示已有密码"的入口 (没有的东西不该摆一个输入框骗人)。
 *      新建/替换连接时密码**只被转发一次**, 不落库不进日志, 也不写进 state 之外的地方。
 *   2. **重建要二次确认 + 新鲜快照**: 后端 `POST /generation/rebuild` 硬要求
 *      `confirm: true` 与一份**人工导出**的快照 id ⇒ 前端如实要求用户填,
 *      **不替用户确认**。
 *   3. **503 原样显示**: AO 用户 id 没配时, 分区那组整体回
 *      `ontology_user_id_not_configured` ⇒ 那句话要**原样**显示,
 *      不许说成「没有分区」(那是把"算不出来"说成"没有")。
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Button, Input, Table, Tag } from 'antd'
import { useAuthStore, hasPermission } from '../stores/auth'
import {
  createConnection,
  deleteConnection,
  getGenerationStatus,
  listConnections,
  listSnapshots,
  listZones,
  rebuildGeneration,
  startGeneration,
  testConnection,
  type OntologyConnection,
  type OntologyConnectionRow,
  type OntologyGenerationStatus,
  type OntologySnapshot,
} from '../api/ontology'
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'

/** ⭐ 写权限码 —— 与后端 `require_permission("ontology:manage")` 同口径。 */
const MANAGE = 'ontology:manage'

/** ⭐ 读权限码 —— 与后端 `require_permission("ontology:read")` 同口径。 */
const READ = 'ontology:read'

/** 新建/替换连接时的表单初值。 */
const EMPTY_CONNECTION = {
  type: 'postgresql',
  host: '',
  port: 5432,
  user: '',
  password: '',
  database: '',
}

/**
 * ⭐ 分区清单的形状 —— AO 的端点是**透传**的, 形状没写死。
 *   ⇒ 数组 / `{data: [...]}` / `{zones: [...]}` 三种都认;
 *   认不出 ⇒ 空数组 (界面上是「还没有分区」)。
 */
function zonesOf(payload: unknown): unknown[] {
  if (Array.isArray(payload)) return payload
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>
    for (const key of ['data', 'zones']) {
      const value = obj[key]
      if (Array.isArray(value)) return value
    }
  }
  return []
}

export default function OntologyDataSource() {
  const user = useAuthStore((s) => s.user)
  const canManage = hasPermission(user, MANAGE)
  const canRead = hasPermission(user, READ)

  const [generation, setGeneration] = useState<OntologyGenerationStatus | null>(null)
  const [generationError, setGenerationError] = useState<string | null>(null)
  const [connections, setConnections] = useState<OntologyConnectionRow[]>([])
  const [connectionsError, setConnectionsError] = useState<string | null>(null)
  const [snapshots, setSnapshots] = useState<OntologySnapshot[]>([])
  const [snapshotsError, setSnapshotsError] = useState<string | null>(null)
  const [zones, setZones] = useState<unknown[]>([])
  const [zonesError, setZonesError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  /** 新建连接的表单 (密码只在这里存在, 提交后立即清空)。 */
  const [draft, setDraft] = useState(EMPTY_CONNECTION)
  /** 重建的二次确认表单。 */
  const [rebuild, setRebuild] = useState({ database: '', snapshotId: '', confirmed: false })
  /** 一次性提示 (成功/失败的短消息)。 */
  const [note, setNote] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setGenerationError(null)
    setConnectionsError(null)
    setSnapshotsError(null)
    setZonesError(null)
    // ⭐ 各数据源**各自**记失败 (分域): 分区取不到不许把连接清单也染成"取不到"
    const [gen, conns, snaps, zoneList] = await Promise.all([
      getGenerationStatus().catch((e: any) => {
        setGenerationError(e?.message ?? '取不到')
        return null
      }),
      listConnections().catch((e: any) => {
        setConnectionsError(e?.message ?? '取不到')
        return null
      }),
      listSnapshots().catch((e: any) => {
        setSnapshotsError(e?.message ?? '取不到')
        return null
      }),
      listZones().catch((e: any) => {
        setZonesError(e?.message ?? '取不到')
        return null
      }),
    ])
    setGeneration(gen)
    setConnections(conns?.data ?? [])
    setSnapshots(snaps?.snapshots ?? [])
    setZones(zonesOf(zoneList))
    setLoading(false)
  }, [])

  useEffect(() => {
    // ⭐ 没有读权限 ⇒ 不发请求 (发了也只会 403)
    if (!canRead) return
    void load()
  }, [canRead, load])

  const generationPhase = fetchPhase({
    loading: loading && !generation && !generationError,
    error: generationError,
    count: generation ? 1 : 0,
  })
  const connectionsPhase = fetchPhase({
    loading: loading && !connectionsError,
    error: connectionsError,
    count: connections.length,
  })
  const snapshotsPhase = fetchPhase({
    loading: loading && !snapshotsError,
    error: snapshotsError,
    count: snapshots.length,
  })
  const zonesPhase = fetchPhase({
    loading: loading && !zonesError,
    error: zonesError,
    count: zones.length,
  })

  /** ⭐ 生成中 ⇒ 两个触发按钮都必须禁用 (后端也会拒, 但界面不该让用户白点)。 */
  const running = generation?.running === true

  const onStart = async () => {
    setNote(null)
    try {
      const res = await startGeneration()
      setNote(`已受理生成：${res.database_name ?? ''}`)
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '发起生成失败')
    }
  }

  const onRebuild = async () => {
    setNote(null)
    try {
      const res = await rebuildGeneration({
        database_name: rebuild.database,
        confirm: true,
        snapshot_id: rebuild.snapshotId,
      })
      setNote(`已受理重建：${res.database_name ?? rebuild.database}`)
      setRebuild({ database: '', snapshotId: '', confirmed: false })
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '发起重建失败')
    }
  }

  const onTest = async (row: OntologyConnectionRow) => {
    setNote(null)
    try {
      const res = await testConnection(row.connection, row.database_name)
      setNote(
        res.success
          ? `连接成功：${row.database_name}`
          : `连接失败：${row.database_name}`,
      )
    } catch (e: any) {
      setNote(e?.message ?? '测试连接失败')
    }
  }

  const onCreate = async () => {
    setNote(null)
    const connection: OntologyConnection = {
      type: draft.type,
      host: draft.host,
      port: draft.port,
      user: draft.user,
      password: draft.password,
      database: draft.database,
    }
    try {
      await createConnection(connection)
      // ⚠️ 密码**只转发一次** ⇒ 提交后立刻从表单里清掉
      setDraft(EMPTY_CONNECTION)
      setNote('已新增连接')
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '新增连接失败')
    }
  }

  const onDelete = async (row: OntologyConnectionRow) => {
    setNote(null)
    try {
      await deleteConnection(row.database_name)
      setNote(`已删除连接：${row.database_name}`)
      await load()
    } catch (e: any) {
      setNote(e?.message ?? '删除连接失败')
    }
  }

  const connectionColumns = useMemo(
    () => [
      { title: '数据库', dataIndex: 'database_name', key: 'database_name' },
      {
        title: '主机',
        key: 'host',
        render: (_: unknown, row: OntologyConnectionRow) => row.connection?.host ?? '—',
      },
      {
        title: '端口',
        key: 'port',
        render: (_: unknown, row: OntologyConnectionRow) => row.connection?.port ?? '—',
      },
      {
        title: '用户',
        key: 'user',
        render: (_: unknown, row: OntologyConnectionRow) => row.connection?.user ?? '—',
      },
      {
        title: '操作',
        key: 'ops',
        render: (_: unknown, row: OntologyConnectionRow) =>
          canManage ? (
            <div className="ontology-row-actions">
              <Button size="small" onClick={() => void onTest(row)}>
                测试
              </Button>
              <Button size="small" danger onClick={() => void onDelete(row)}>
                删除
              </Button>
            </div>
          ) : (
            <span className="ontology-muted">只读</span>
          ),
      },
    ],
    [canManage],
  )

  const snapshotColumns = useMemo(
    () => [
      { title: '文件名', dataIndex: 'filename', key: 'filename' },
      { title: '数据库', dataIndex: 'database_name', key: 'database_name' },
      { title: '格式', dataIndex: 'format', key: 'format' },
      {
        title: '生成时间',
        key: 'created_at',
        render: (_: unknown, row: OntologySnapshot) => new Date(row.created_at * 1000).toLocaleString(),
      },
    ],
    [],
  )

  return (
    <div className="ontology-datasource">
      {/* ⭐ 没有读权限 ⇒ **只说「没有权限」**: 下面那些「还没有连接 / 没有快照」
          的空态在没权限时是**假话** (真相是"读不到") ⇒ 一律不渲染。 */}
      {!canRead ? (
        <div className="ontology-panel" data-testid="ontology-no-permission">
          当前账号没有本体读取权限（{READ}）。
        </div>
      ) : (
        <>
      {/* ---------- 语义编译 ---------- */}
      <section className="ontology-panel">
        <header className="ontology-panel-head">语义编译</header>
        {generationPhase === 'error' ? (
          <FetchNotice phase={generationPhase} error={generationError} onRetry={() => void load()} />
        ) : null}
        {generationPhase === 'ready' && generation ? (
          <div className="ontology-generation">
            <Tag color={running ? 'processing' : 'default'}>
              {running ? '生成中' : '空闲'}
            </Tag>
            <span className="ontology-muted">
              最近成功：{generation.last_success_at ?? '—'}
            </span>
            <span className="ontology-muted">
              最近失败：{generation.last_failure_at ?? '—'}
            </span>
            {canManage ? (
              <div className="ontology-row-actions">
                <Button size="small" disabled={running} onClick={() => void onStart()}>
                  增量生成
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* ⭐ 全量重建: 二次确认 + 人工导出的新鲜快照 id —— 不替用户确认 */}
        {canManage ? (
          <div className="ontology-rebuild">
            <Input
              size="small"
              placeholder="重建用的 database_name"
              value={rebuild.database}
              onChange={(e) => setRebuild((p) => ({ ...p, database: e.target.value }))}
              className="ontology-rebuild-input"
            />
            <Input
              size="small"
              placeholder="人工导出的快照 id"
              value={rebuild.snapshotId}
              onChange={(e) => setRebuild((p) => ({ ...p, snapshotId: e.target.value }))}
              className="ontology-rebuild-input"
            />
            <label className="ontology-rebuild-confirm">
              <input
                type="checkbox"
                checked={rebuild.confirmed}
                onChange={(e) => setRebuild((p) => ({ ...p, confirmed: e.target.checked }))}
              />
              我确认执行全量重建
            </label>
            <Button
              size="small"
              danger
              disabled={
                running ||
                !rebuild.confirmed ||
                rebuild.database.trim() === '' ||
                rebuild.snapshotId.trim() === ''
              }
              onClick={() => void onRebuild()}
            >
              全量重建
            </Button>
          </div>
        ) : null}
      </section>

      {/* ---------- 数据源连接 ---------- */}
      <section className="ontology-panel">
        <header className="ontology-panel-head">数据源连接</header>
        <Table
          size="small"
          rowKey="database_name"
          columns={connectionColumns}
          dataSource={connections}
          pagination={false}
          locale={{
            emptyText: (
              <FetchNotice
                phase={connectionsPhase}
                error={connectionsError}
                emptyText="还没有配置数据源连接。"
                onRetry={() => void load()}
              />
            ),
          }}
        />
        {/* ⭐ 已有连接的密码**不在这里** —— AO 已经剥掉了, 没有的东西不摆输入框 */}
        {canManage ? (
          <div className="ontology-connection-form">
            <Input
              size="small"
              placeholder="host"
              value={draft.host}
              onChange={(e) => setDraft((p) => ({ ...p, host: e.target.value }))}
              className="ontology-connection-input"
            />
            <Input
              size="small"
              placeholder="port"
              value={String(draft.port)}
              onChange={(e) => setDraft((p) => ({ ...p, port: Number(e.target.value) || 5432 }))}
              className="ontology-connection-input ontology-connection-input-narrow"
            />
            <Input
              size="small"
              placeholder="user"
              value={draft.user}
              onChange={(e) => setDraft((p) => ({ ...p, user: e.target.value }))}
              className="ontology-connection-input"
            />
            <Input.Password
              size="small"
              placeholder="password（只转发，不回显）"
              value={draft.password}
              onChange={(e) => setDraft((p) => ({ ...p, password: e.target.value }))}
              className="ontology-connection-input"
            />
            <Input
              size="small"
              placeholder="database"
              value={draft.database}
              onChange={(e) => setDraft((p) => ({ ...p, database: e.target.value }))}
              className="ontology-connection-input"
            />
            <Button size="small" onClick={() => void onCreate()}>
              新增连接
            </Button>
          </div>
        ) : null}
      </section>

      {/* ---------- 本地快照 ---------- */}
      <section className="ontology-panel">
        <header className="ontology-panel-head">本地快照</header>
        <Table
          size="small"
          rowKey="id"
          columns={snapshotColumns}
          dataSource={snapshots}
          pagination={false}
          locale={{
            emptyText: (
              <FetchNotice
                phase={snapshotsPhase}
                error={snapshotsError}
                emptyText="还没有本地快照。"
                onRetry={() => void load()}
              />
            ),
          }}
        />
      </section>

      {/* ---------- 分区 ---------- */}
      <section className="ontology-panel" data-testid="ontology-zones">
        <header className="ontology-panel-head">分区</header>
        {zonesPhase === 'error' ? (
          <FetchNotice
            phase={zonesPhase}
            error={zonesError}
            onRetry={() => void load()}
          />
        ) : null}
        {zonesPhase === 'empty' ? (
          <FetchNotice phase={zonesPhase} emptyText="还没有分区。" />
        ) : null}
        {zonesPhase === 'ready' ? (
          <ul className="ontology-zone-list">
            {zones.map((z, i) => (
              <li key={i} className="ontology-zone-item">
                {JSON.stringify(z)}
              </li>
            ))}
          </ul>
        ) : null}
      </section>
        </>
      )}

      {note ? (
        <div className="ontology-note" data-testid="ontology-note">
          {note}
        </div>
      ) : null}
    </div>
  )
}
