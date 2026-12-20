/**
 * components/pages/WorkspacePage.tsx — 登录后的统一工作台首页
 *
 * 聚合设备、报警、工单、任务与待审批。每个数据源独立判相：失败显示错误提示，
 * 不把“取不到”渲染成 0。
 */

import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Col, Empty, Progress, Row, Segmented, Spin, Statistic } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { getWorkspace, type WorkspaceData, type WorkspacePerspective } from '../../api/workspace'

const PERSPECTIVES: { label: string; value: WorkspacePerspective }[] = [
  { label: '全部', value: 'all' },
  { label: '本团队', value: 'team' },
  { label: '本人', value: 'self' },
]

function SourceError({ error }: { error?: string }) {
  return <Alert type="error" showIcon message="这份数据取不到" description={error || '请求失败'} />
}

export default function WorkspacePage() {
  const [perspective, setPerspective] = useState<WorkspacePerspective>('all')
  const [data, setData] = useState<WorkspaceData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await getWorkspace(perspective))
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
      setData(null)
    } finally {
      setLoading(false)
    }
  }, [perspective])

  useEffect(() => {
    void load()
  }, [load])

  const sourceOk = (name: 'equipment' | 'tasks' | 'approvals') =>
    data?.sources[name]?.status === 'ok'
  const valueOrDash = (ok: boolean, value: number | null | undefined) =>
    ok && value != null ? value : '—'

  return (
    <div className="ops-page" data-testid="workspace-page">
      <div className="ops-page-inner">
        <header className="ops-page-head">
          <div>
            <h2 className="ops-page-title">工作台</h2>
            <p className="ops-page-subtitle">设备运行、任务推进与待审批的统一入口</p>
          </div>
          <div className="contract-actions">
            <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
              刷新
            </Button>
          </div>
        </header>

        <Card size="small" title="查看视角">
          <Segmented
            aria-label="工作台视角"
            value={perspective}
            options={PERSPECTIVES}
            onChange={(value) => setPerspective(value as WorkspacePerspective)}
          />
        </Card>

        {error ? (
          <Alert type="error" showIcon message="工作台加载失败" description={error} />
        ) : loading && !data ? (
          <div className="app-empty-state"><Spin /></div>
        ) : data ? (
          <>
            <Row gutter={[16, 16]} data-testid="workspace-kpis">
              {[
                ['设备总数', valueOrDash(sourceOk('equipment'), data.kpis.equipment_total)],
                ['活动报警', valueOrDash(sourceOk('equipment'), data.kpis.active_alarms)],
                ['未关闭工单', valueOrDash(sourceOk('equipment'), data.kpis.open_work_orders)],
                ['进行中任务', valueOrDash(sourceOk('tasks'), data.kpis.active_tasks)],
                ['待我审批', valueOrDash(sourceOk('approvals'), data.kpis.pending_approvals)],
              ].map(([label, value]) => (
                <Col xs={24} sm={12} lg={8} xl={4} key={String(label)}>
                  <Card size="small"><Statistic title={label} value={value} /></Card>
                </Col>
              ))}
            </Row>

            <Row gutter={[16, 16]}>
              <Col xs={24} lg={12}>
                <Card size="small" title="设备与工单" data-testid="workspace-equipment-panel">
                  {!sourceOk('equipment') ? <SourceError error={data.sources.equipment.error} /> : (
                    <ul className="workspace-status-list">
                      {Object.entries(data.equipment.by_state || {}).map(([state, count]) => (
                        <li key={state}><span>{state}</span><strong>{count}</strong></li>
                      ))}
                      {Object.keys(data.equipment.by_state || {}).length === 0 && <li>暂无设备状态记录</li>}
                    </ul>
                  )}
                </Card>
              </Col>
              <Col xs={24} lg={12}>
                <Card size="small" title="任务趋势 · 按状态" data-testid="workspace-trend-panel">
                  {!sourceOk('tasks') ? <SourceError error={data.sources.tasks.error} /> :
                    Object.entries(data.tasks.by_status || {}).map(([status, count]) => {
                      const total = Math.max(1, data.tasks.total || 0)
                      return <Progress key={status} percent={Math.round((count / total) * 100)} format={() => `${status} · ${count}`} />
                    })}
                  {sourceOk('tasks') && Object.keys(data.tasks.by_status || {}).length === 0 && <Empty description="暂无任务" />}
                </Card>
              </Col>
              <Col xs={24} lg={12}>
                <Card size="small" title="待审批" data-testid="workspace-approvals-panel">
                  {!sourceOk('approvals') ? <SourceError error={data.sources.approvals.error} /> :
                    (data.approvals.recent || []).length === 0 ? <Empty description="暂无待办审批" /> : (
                      <ul className="workspace-status-list">
                        {(data.approvals.recent || []).map((item) => (
                          <li key={item.id}><span>{item.task_title || `审批 #${item.id}`}</span><strong>{item.status}</strong></li>
                        ))}
                      </ul>
                    )}
                </Card>
              </Col>
              <Col xs={24} lg={12}>
                <Card size="small" title="最近动态" data-testid="workspace-activity-panel">
                  {!sourceOk('tasks') ? <SourceError error={data.sources.tasks.error} /> :
                    (data.tasks.recent || []).length === 0 ? <Empty description="暂无动态" /> : (
                      <ul className="workspace-status-list">
                        {(data.tasks.recent || []).map((item) => (
                          <li key={item.task_id}><span>{item.title}</span><strong>{item.status}</strong></li>
                        ))}
                      </ul>
                    )}
                </Card>
              </Col>
            </Row>
          </>
        ) : null}
      </div>
    </div>
  )
}
