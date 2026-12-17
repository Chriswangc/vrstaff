/**
 * ============================================================
 * DeviceDetailBody.tsx — 设备详情抽屉正文 (拓扑 / 测点时序 / 告警 / 工单)
 * ============================================================
 *
 * 对应后端 GET /api/devices/{asset_no}（`app/api/operations.py`）。
 *
 * ⭐ 数据纪律:
 *   · `state: null` = 没有状态记录 ⇒ 显示「无状态记录」, 不冒充 idle。
 *   · 拓扑节点可点 ⇒ 走 openDrawer('device', { assetNo }) 换看另一台
 *     (全局只有一个抽屉, 换载荷不叠抽屉)。
 *   · 加载失败 / 404 走 FetchNotice（取不到 ≠ 没有）。
 */

import { useCallback, useEffect, useState } from 'react'
import { Button, Table } from 'antd'
import {
  getDeviceDetail,
  type AlarmRow,
  type DeviceDetail,
  type InspectionRow,
  type MeasurementPoint,
  type WorkOrderRow,
} from '../api/operations'
import FetchNotice from './FetchNotice'
import PageEmpty from './PageEmpty'
import SemanticTag from './SemanticTag'
import DeviceSeriesChart from './DeviceSeriesChart'
import { fetchPhase } from './fetchState'
import { useDrawerStore } from '../stores/drawer'

const STATE_TONE: Record<string, string> = {
  running: 'var(--success)',
  fault: 'var(--danger)',
  maintenance: 'var(--warning)',
  standby: 'var(--text-tertiary)',
  decommissioned: 'var(--text-tertiary)',
}

const SEVERITY_TONE: Record<string, string> = {
  critical: 'var(--danger)',
  major: 'var(--warning)',
  minor: 'var(--text-tertiary)',
}

const WO_STATUS_TONE: Record<string, string> = {
  open: 'var(--warning)',
  in_progress: 'var(--brand-text)',
  closed: 'var(--success)',
  cancelled: 'var(--text-tertiary)',
}

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  return String(iso).replace('T', ' ').slice(0, 19)
}

function fmtNum(v: number | null | undefined): string {
  if (typeof v !== 'number') return '—'
  return Number.isInteger(v) ? String(v) : v.toFixed(2)
}

export default function DeviceDetailBody({ assetNo }: { assetNo: string }) {
  const openDrawer = useDrawerStore((s) => s.open)
  const [detail, setDetail] = useState<DeviceDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!assetNo) {
      setDetail(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      setDetail(await getDeviceDetail(assetNo))
    } catch (e: unknown) {
      setDetail(null)
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }, [assetNo])

  useEffect(() => {
    void load()
  }, [load])

  if (!assetNo) {
    return <PageEmpty size="panel" description="未指定设备" />
  }

  const phase = fetchPhase({ loading, error, count: detail ? 1 : 0 })

  if (phase !== 'ready' && phase !== 'loading') {
    return (
      <div className="device-detail">
        <FetchNotice
          phase={phase}
          error={error}
          onRetry={() => void load()}
          emptyText={<PageEmpty size="panel" description="这台设备还没有详情数据" />}
        />
      </div>
    )
  }

  if (loading && !detail) {
    return (
      <div className="device-detail">
        <div className="app-skeleton-bar" />
        <div className="app-skeleton-bar" />
      </div>
    )
  }

  if (!detail) return null

  const eq = detail.equipment
  const points: MeasurementPoint[] = eq.measurement_points ?? []
  const parent = detail.topology.parent
  const children = detail.topology.children ?? []

  return (
    <div className="device-detail">
      {/* ---------- 概要 ---------- */}
      <div className="device-summary">
        <div>
          <div className="device-summary-name">{eq.name}</div>
          <div className="ops-muted">
            <span className="ops-code">{eq.asset_no}</span> · {eq.category} · {eq.location}
          </div>
        </div>
        {detail.state ? (
          <SemanticTag
            tone={STATE_TONE[detail.state.state] ?? 'var(--text-tertiary)'}
            variant="solid"
          >
            {detail.state.state}
          </SemanticTag>
        ) : (
          <span className="ops-muted">无状态记录</span>
        )}
      </div>

      {/* ---------- 基本信息 ---------- */}
      <section className="device-detail-section">
        <h3 className="contract-section-title">基本信息</h3>
        <dl className="device-kv">
          <dt>设备编号</dt>
          <dd>
            <span className="ops-code">{eq.asset_no}</span>
          </dd>
          <dt>关键度</dt>
          <dd>{eq.criticality}</dd>
          <dt>安装位置</dt>
          <dd>{eq.location}</dd>
          <dt>运行状态</dt>
          <dd>{detail.state ? detail.state.state : '无状态记录'}</dd>
          <dt>状态更新时间</dt>
          <dd>{detail.state ? fmtTime(detail.state.updated_at) : '—'}</dd>
        </dl>
      </section>

      {/* ---------- 拓扑 ---------- */}
      <section className="device-detail-section">
        <h3 className="contract-section-title">设备拓扑</h3>
        {parent || children.length > 0 ? (
          <div className="device-topology">
            {parent && (
              <>
                <button
                  type="button"
                  className="device-topology-node"
                  onClick={() => openDrawer('device', { assetNo: parent.asset_no })}
                >
                  <span className="ops-code">{parent.asset_no}</span>
                  <span>{parent.name ?? '父设备'}</span>
                </button>
                <span className="ops-muted" aria-hidden="true">→</span>
              </>
            )}
            <span className="device-topology-node">
              <span className="ops-code">{eq.asset_no}</span>
              <span>{eq.name}</span>
            </span>
            {children.length > 0 && <span className="ops-muted" aria-hidden="true">→</span>}
            {children.map((c) => (
              <button
                key={c.asset_no}
                type="button"
                className="device-topology-node"
                onClick={() => openDrawer('device', { assetNo: c.asset_no })}
              >
                <span className="ops-code">{c.asset_no}</span>
                <span>{c.name ?? c.category ?? '子设备'}</span>
              </button>
            ))}
          </div>
        ) : (
          <span className="ops-muted">该设备没有上下游拓扑关系</span>
        )}
      </section>

      {/* ---------- 测点时序 ---------- */}
      <section className="device-detail-section">
        <h3 className="contract-section-title">测点时序（最近 60 点）</h3>
        {points.length === 0 ? (
          <span className="ops-muted">该设备没有登记测点</span>
        ) : (
          <div className="device-series-list">
            {points.map((p) => {
              const series = detail.series[p.point_code] ?? []
              const latest = detail.latest_values[p.point_code]
              const range =
                p.normal_min != null || p.normal_max != null
                  ? `正常范围 ${fmtNum(p.normal_min)} – ${fmtNum(p.normal_max)} ${p.unit}`
                  : '未声明正常范围'
              return (
                <div key={p.point_code} className="device-series-card">
                  <div className="device-series-meta">
                    <div>
                      <span className="ops-code">{p.point_code}</span>{' '}
                      <span className="ops-muted">
                        {p.medium} · {range}
                      </span>
                    </div>
                    <span className="ops-code">
                      最新 {latest != null ? fmtNum(latest) : '—'} {p.unit}
                    </span>
                  </div>
                  <DeviceSeriesChart
                    points={series}
                    unit={p.unit}
                    normalMin={p.normal_min}
                    normalMax={p.normal_max}
                    label={p.point_code}
                  />
                </div>
              )
            })}
          </div>
        )}
      </section>

      {/* ---------- 告警 ---------- */}
      <section className="device-detail-section">
        <h3 className="contract-section-title">最近告警</h3>
        {detail.alarms.length === 0 ? (
          <span className="ops-muted">没有告警记录</span>
        ) : (
          <Table<AlarmRow>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={detail.alarms}
            locale={{ emptyText: '—' }}
            scroll={{ x: 'max-content' }}
            columns={[
              { title: '时间', dataIndex: 'alarm_time', width: 150, render: (v: string) => fmtTime(v) },
              { title: '测点', dataIndex: 'point_code', width: 140, render: (v: string) => <span className="ops-code">{v}</span> },
              { title: '等级', dataIndex: 'severity', width: 80, render: (v: string) => (
                <SemanticTag tone={SEVERITY_TONE[v] ?? 'var(--text-tertiary)'} variant="dot">{v}</SemanticTag>
              ) },
              { title: '报警代码', dataIndex: 'alarm_code', width: 110 },
              { title: '描述', dataIndex: 'message' },
              { title: '状态', dataIndex: 'status', width: 100 },
            ]}
          />
        )}
      </section>

      {/* ---------- 关联工单 ---------- */}
      <section className="device-detail-section">
        <h3 className="contract-section-title">关联工单</h3>
        {detail.work_orders.length === 0 ? (
          <span className="ops-muted">没有关联工单</span>
        ) : (
          <Table<WorkOrderRow>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={detail.work_orders}
            locale={{ emptyText: '—' }}
            scroll={{ x: 'max-content' }}
            columns={[
              { title: 'ID', dataIndex: 'id', width: 60 },
              { title: '类型', dataIndex: 'type', width: 100 },
              { title: '优先级', dataIndex: 'priority', width: 80 },
              {
                title: '状态',
                dataIndex: 'status',
                width: 100,
                render: (v: string) => (
                  <SemanticTag tone={WO_STATUS_TONE[v] ?? 'var(--text-tertiary)'} variant="dot">
                    {v}
                  </SemanticTag>
                ),
              },
              { title: '描述', dataIndex: 'description' },
              { title: '创建时间', dataIndex: 'created_at', width: 150, render: (v: string) => fmtTime(v) },
            ]}
          />
        )}
      </section>

      {/* ---------- 巡检记录 ---------- */}
      <section className="device-detail-section">
        <h3 className="contract-section-title">巡检记录</h3>
        {detail.inspections.length === 0 ? (
          <span className="ops-muted">没有巡检记录</span>
        ) : (
          <Table<InspectionRow>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={detail.inspections}
            locale={{ emptyText: '—' }}
            scroll={{ x: 'max-content' }}
            columns={[
              { title: '巡检时间', dataIndex: 'inspected_at', width: 150, render: (v: string) => fmtTime(v) },
              { title: '巡检人', dataIndex: 'inspector', width: 100 },
              { title: '结果', dataIndex: 'result', width: 90 },
              { title: '备注', dataIndex: 'notes' },
            ]}
          />
        )}
      </section>

      <div className="contract-actions">
        <Button size="small" onClick={() => void load()}>
          刷新
        </Button>
      </div>
    </div>
  )
}
