/**
 * ============================================================
 * DevicesPage.tsx — 资产 · 设备台账 (运维工作台)
 * ============================================================
 *
 * 对应后端 GET /api/devices（`app/api/operations.py`）。
 *
 * ⭐ 两条纪律:
 *   1. 「取不到」与「没有」分开: 失败走 FetchNotice(error), 真空走
 *      PageEmpty(panel), 判定收口在 fetchState.ts::fetchPhase。
 *   2. **状态缺失 ≠ 空闲**: 后端没有 device_state 行时给 `state: null`,
 *      这里显示「无状态记录」而不是绿色「运行中」。
 *   3. 行点击 ⇒ 全局右抽屉 `device`（AppDrawer → DeviceDetailBody），
 *      不在本页内塞详情。
 */

import { useCallback, useEffect, useState } from 'react'
import { Button, Input, Select, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { getDevices, type DeviceRow } from '../../api/operations'
import FetchNotice from '../FetchNotice'
import PageEmpty from '../PageEmpty'
import SemanticTag from '../SemanticTag'
import { fetchPhase } from '../fetchState'
import { useDrawerStore } from '../../stores/drawer'

const CRITICALITY_TONE: Record<string, string> = {
  A: 'var(--danger)',
  B: 'var(--warning)',
  C: 'var(--text-tertiary)',
}

const STATE_TONE: Record<string, string> = {
  running: 'var(--success)',
  fault: 'var(--danger)',
  maintenance: 'var(--warning)',
  standby: 'var(--text-tertiary)',
  decommissioned: 'var(--text-tertiary)',
}

const STATE_LABEL: Record<string, string> = {
  running: '运行中',
  fault: '故障',
  maintenance: '检修中',
  standby: '待机',
  decommissioned: '已停用',
}

export default function DevicesPage() {
  const openDrawer = useDrawerStore((s) => s.open)
  const [rows, setRows] = useState<DeviceRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [category, setCategory] = useState('')
  const [criticality, setCriticality] = useState<string | undefined>(undefined)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await getDevices({
        category: category.trim() || undefined,
        criticality,
        limit: 200,
      })
      setRows(res.devices)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
      setRows([])
    } finally {
      setLoading(false)
    }
  }, [category, criticality])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    const detail = new URLSearchParams(window.location.search).get('detail')
    if (detail) openDrawer('device', { assetNo: detail })
  }, [openDrawer])

  // ⭐ 2026-12-21 评审修复: 抽屉关掉后把 ?detail 从地址栏摘掉 (与 DetailDrawer 同规则),
  //   否则关闭后刷新/后退会把抽屉又弹出来。
  const drawerKind = useDrawerStore((s) => s.kind)
  useEffect(() => {
    if (useDrawerStore.getState().kind === 'device') return
    const url = new URL(window.location.href)
    if (!url.searchParams.has('detail')) return
    url.searchParams.delete('detail')
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}`)
  }, [drawerKind])

  const phase = fetchPhase({ loading, error, count: rows.length })

  return (
    <div className="ops-page">
      <div className="ops-page-inner">
        <header className="ops-page-head">
          <div>
            <h2 className="ops-page-title">设备台账</h2>
            <p className="ops-page-subtitle">
              台账主数据 + 当前运行状态。点击任意一行打开设备详情（拓扑 / 测点时序 / 告警 / 工单）。
            </p>
          </div>
          <div className="contract-actions">
            <Button size="small" icon={<ReloadOutlined />} onClick={() => void load()}>
              刷新
            </Button>
          </div>
        </header>

        <div className="ops-card">
          <div className="contract-actions">
            <Input
              size="small"
              allowClear
              placeholder="按类别筛选（泵类 / 电机 / 压缩机…）"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              onPressEnter={() => void load()}
              className="fe-input-cap"
              aria-label="类别筛选"
            />
            <Select
              size="small"
              allowClear
              placeholder="关键度"
              value={criticality}
              onChange={(v) => setCriticality(v)}
              options={[
                { value: 'A', label: 'A 类' },
                { value: 'B', label: 'B 类' },
                { value: 'C', label: 'C 类' },
              ]}
              className="fe-select-cap"
              aria-label="关键度筛选"
            />
          </div>
        </div>

        <div className="ops-card">
          <Table<DeviceRow>
            size="small"
            rowKey="asset_no"
            loading={loading}
            dataSource={rows}
            pagination={{ pageSize: 20, showSizeChanger: false, hideOnSinglePage: true }}
            scroll={{ x: 'max-content' }}
            onRow={(record) => ({
              onClick: () => {
                const url = new URL(window.location.href)
                url.searchParams.set('detail', record.asset_no)
                // ⭐ 2026-12-21 评审修复: 保留 React Router 的 history.state (usr/key/idx)。
                window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}`)
                openDrawer('device', { assetNo: record.asset_no })
              },
            })}
            rowClassName="ops-row-clickable"
            locale={{
              emptyText: (
                <FetchNotice
                  compact
                  phase={phase}
                  error={error}
                  onRetry={() => void load()}
                  emptyText={<PageEmpty size="panel" description="这个筛选条件下还没有设备" />}
                />
              ),
            }}
            columns={[
              {
                title: '设备编号',
                dataIndex: 'asset_no',
                width: 130,
                render: (v: string) => <span className="ops-code">{v}</span>,
              },
              {
                title: '名称',
                dataIndex: 'name',
                render: (v: string) => <span className="ops-cell-text">{v}</span>,
              },
              { title: '类别', dataIndex: 'category', width: 110 },
              {
                title: '关键度',
                dataIndex: 'criticality',
                width: 90,
                render: (v: string) => (
                  <SemanticTag tone={CRITICALITY_TONE[v] ?? 'var(--text-tertiary)'} variant="dot">
                    {v}
                  </SemanticTag>
                ),
              },
              { title: '安装位置', dataIndex: 'location', width: 160 },
              {
                title: '当前状态',
                dataIndex: 'state',
                width: 130,
                render: (_: unknown, row: DeviceRow) =>
                  row.state ? (
                    <SemanticTag
                      tone={STATE_TONE[row.state.state] ?? 'var(--text-tertiary)'}
                      variant="dot"
                    >
                      {STATE_LABEL[row.state.state] ?? row.state.state}
                    </SemanticTag>
                  ) : (
                    <span className="ops-muted">无状态记录</span>
                  ),
              },
            ]}
          />
        </div>
      </div>
    </div>
  )
}
