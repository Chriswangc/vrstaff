/**
 * 登录后的统一概览。
 *
 * 先回答“现在要处理什么”，再展示设备与客户经营进展。每个数据源独立判相，
 * 缺失、无权限与无记录分开显示；链接只进入当前账号可见的已登记页面。
 */

import { useCallback, useEffect, useState } from 'react'
import { Button, Segmented, Spin } from 'antd'
import {
  ArrowRightOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { getWorkspace, type WorkspaceData, type WorkspacePerspective } from '../../api/workspace'
import { viewPath, type View } from '../../views'
import { fetchPhase } from '../fetchState'

const PERSPECTIVES: { label: string; value: WorkspacePerspective }[] = [
  { label: '全部', value: 'all' },
  { label: '本团队', value: 'team' },
  { label: '本人', value: 'self' },
]

const KIND_LABEL: Record<string, string> = {
  alarm: '设备报警',
  approval: '业务审批',
  task: '智能体任务',
}

const STATE_LABEL: Record<string, string> = {
  running: '运行',
  stopped: '停机',
  fault: '故障',
  maintenance: '检修',
  unrecorded: '未采集',
}

function formatTime(value?: string) {
  if (!value) return '更新时间未知'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit' }).format(date)
}

function formatMoney(value: unknown) {
  const amount = Number(value ?? 0)
  if (!Number.isFinite(amount)) return '—'
  return new Intl.NumberFormat('zh-CN', {
    style: 'currency',
    currency: 'CNY',
    maximumFractionDigits: 0,
  }).format(amount)
}

function SourceError({ error }: { error?: string }) {
  return (
    <div className="overview-source-error" role="alert">
      <strong>这份数据取不到</strong>
      <span>{error || '请求失败，其他面板仍可继续查看。'}</span>
    </div>
  )
}

function EmptyLine({ children }: { children: string }) {
  return <p className="overview-empty">{children}</p>
}

function sourceOk(data: WorkspaceData, name: 'equipment' | 'tasks' | 'approvals' | 'crm') {
  return data.sources[name]?.status === 'ok'
}

function valueOrDash(ok: boolean, value: number | null | undefined) {
  return ok && value != null ? value : '—'
}

export default function WorkspacePage() {
  const navigate = useNavigate()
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

  const go = (view: string, query?: Record<string, string | number>) => {
    const target = view as View
    const params = new URLSearchParams()
    Object.entries(query || {}).forEach(([key, value]) => params.set(key, String(value)))
    const suffix = params.toString() ? `?${params.toString()}` : ''
    navigate(`${viewPath(target)}${suffix}`)
  }

  const crmError = data && data.sources.crm?.status !== 'ok'
    ? data.sources.crm?.error || 'CRM 聚合失败'
    : null
  const equipmentOk = data ? sourceOk(data, 'equipment') : false
  const tasksOk = data ? sourceOk(data, 'tasks') : false
  const approvalsOk = data ? sourceOk(data, 'approvals') : false
  const crmOk = data ? sourceOk(data, 'crm') : false
  const tasksError = data && data.sources.tasks?.status !== 'ok' ? data.sources.tasks?.error : undefined
  const taskPhase = fetchPhase({
    loading,
    error: tasksError,
    count: Object.keys(data?.tasks.by_status || {}).length,
  })

  return (
    <div className="ops-page overview-page" data-testid="workspace-page">
      <div className="ops-page-inner overview-inner">
        <header className="overview-heading">
          <div>
            <p className="overview-eyebrow">统一概览 <span aria-hidden="true">/</span> 企业运营</p>
            <h2 className="overview-title">工作台</h2>
            <p className="overview-subtitle">设备运行、客户经营与待处理事项，按当前账号的数据范围汇总。</p>
          </div>
          <div className="overview-controls">
            <Segmented
              aria-label="工作台查看范围"
              value={perspective}
              options={PERSPECTIVES.filter((item) => !data?.available_perspectives || data.available_perspectives.includes(item.value))}
              onChange={(value) => setPerspective(value as WorkspacePerspective)}
            />
            <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>刷新</Button>
          </div>
        </header>

        {error ? (
          <div className="overview-global-error" role="alert">
            <strong>工作台暂时无法加载</strong>
            <span>{error}</span>
            <Button onClick={() => void load()}>重新加载</Button>
          </div>
        ) : loading && !data ? (
          <div className="overview-loading"><Spin /><span>正在汇总授权范围内的数据</span></div>
        ) : data ? (
          <>
            <section className="overview-priorities" aria-labelledby="overview-priorities-title">
              <div className="overview-section-head">
                <div>
                  <p className="overview-section-kicker">待处理</p>
                  <h3 id="overview-priorities-title" className="overview-section-title">现在需要处理</h3>
                </div>
                <span className="overview-updated"><ClockCircleOutlined /> 更新于 {formatTime(data.generated_at)}</span>
              </div>
              {(data.priorities || []).length > 0 ? (
                <div className="overview-priority-grid">
                  {(data.priorities || []).slice(0, 6).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="overview-priority"
                      data-severity={item.severity}
                      onClick={() => go(item.target_view, item.target_query)}
                    >
                      <span className="overview-priority-kind">{KIND_LABEL[item.kind] || item.kind}</span>
                      <strong>{item.title}</strong>
                      <span className="overview-priority-detail">{item.detail || '等待处理'}</span>
                      <ArrowRightOutlined className="overview-priority-arrow" />
                    </button>
                  ))}
                </div>
              ) : (
                  <div className="overview-clear">
                    <CheckCircleOutlined className="overview-clear-icon" />
                  <span>当前没有需要立即处理的报警、审批或失败任务。</span>
                </div>
              )}
            </section>

            <section className="overview-kpis" data-testid="workspace-kpis" aria-label="核心指标">
              <div className="overview-kpi">
                <span>设备总数</span>
                <strong>{valueOrDash(equipmentOk, data.kpis.equipment_total)}</strong>
                <small>当前数据范围内已登记设备</small>
              </div>
              <div className="overview-kpi overview-kpi-alert">
                <span>活动报警</span>
                <strong>{valueOrDash(equipmentOk, data.kpis.active_alarms)}</strong>
                <small>等待确认或处置</small>
              </div>
              <div className="overview-kpi">
                <span>未关闭工单</span>
                <strong>{valueOrDash(equipmentOk, data.kpis.open_work_orders)}</strong>
                <small>仍在执行或待验收</small>
              </div>
              <div className="overview-kpi">
                <span>进行中任务</span>
                <strong>{valueOrDash(tasksOk, data.kpis.active_tasks)}</strong>
                <small>包含等待审批与复核</small>
              </div>
              <div className="overview-kpi">
                <span>待我审批</span>
                <strong>{valueOrDash(approvalsOk, data.kpis.pending_approvals)}</strong>
                <small>当前范围内的业务审批</small>
              </div>
            </section>

            <div className="overview-domain-grid">
              <section className="overview-panel" data-testid="workspace-equipment-panel">
                <div className="overview-panel-head">
                  <div><p className="overview-panel-kicker">设备运维</p><h3>运行状态</h3></div>
                  <Button type="text" size="small" onClick={() => go('devices')}>设备台账 <ArrowRightOutlined /></Button>
                </div>
                {!equipmentOk ? <SourceError error={data.sources.equipment.error} /> : (
                  <div className="overview-panel-body">
                    <div className="overview-device-counts">
                      <div><span>在线设备记录</span><strong>{valueOrDash(true, data.equipment.total)}</strong></div>
                      <div><span>等待处置的报警</span><strong>{valueOrDash(true, data.equipment.active_alarms)}</strong></div>
                      <div><span>未关闭检修工单</span><strong>{valueOrDash(true, data.equipment.open_work_orders)}</strong></div>
                    </div>
                    {Object.keys(data.equipment.by_state || {}).length > 0 ? (
                      <div className="overview-bars" aria-label="设备状态分布">
                        {Object.entries(data.equipment.by_state || {}).map(([state, count]) => {
                          const total = Math.max(1, data.equipment.total || 0)
                          return (
                            <div className="overview-bar-row" key={state}>
                              <span>{STATE_LABEL[state] || state}</span>
                              <progress value={count} max={total} aria-label={`${STATE_LABEL[state] || state} ${count}`} />
                              <strong>{count}</strong>
                            </div>
                          )
                        })}
                      </div>
                    ) : <EmptyLine>当前范围没有设备状态记录。</EmptyLine>}
                  </div>
                )}
                <footer className="overview-panel-foot"><span>{formatTime(data.sources.equipment?.as_of)}</span><span>设备状态与检修工单</span></footer>
              </section>

              <section className="overview-panel" data-testid="workspace-crm-panel">
                <div className="overview-panel-head">
                  <div><p className="overview-panel-kicker">客户经营</p><h3>业务进展</h3></div>
                  <Button type="text" size="small" onClick={() => go('business-overview')}>经营概览 <ArrowRightOutlined /></Button>
                </div>
                {!crmOk ? <div data-testid="workspace-funnel-panel"><SourceError error={crmError || undefined} /></div> : (
                  <div className="overview-panel-body">
                    {data.crm?.metrics && Object.keys(data.crm.metrics).length > 0 ? (
                      <div className="overview-customer-metrics" data-testid="workspace-crm-kpis">
                        <div><span>客户资产</span><strong>{data.crm.metrics.customers ?? 0}</strong></div>
                        <div><span>待跟进线索</span><strong>{data.crm.metrics.leads_pending ?? 0}</strong></div>
                        <div><span>进行中商机</span><strong>{formatMoney(data.crm.metrics.opportunity_amount)}</strong></div>
                        <div><span>已成交金额</span><strong>{formatMoney(data.crm.metrics.won_amount)}</strong></div>
                      </div>
                    ) : <EmptyLine>当前范围没有客户经营指标。</EmptyLine>}
                    <div data-testid="workspace-funnel-panel">
                      <p className="overview-subhead">商机阶段</p>
                      {Object.keys(data.crm?.funnel || {}).length > 0 ? (
                        <div className="overview-bars">
                          {Object.entries(data.crm?.funnel || {}).map(([stage, item]) => {
                            const max = Math.max(1, ...Object.values(data.crm?.funnel || {}).map((entry) => entry.count))
                            return (
                              <div className="overview-bar-row" key={stage}>
                                <span>{stage}</span>
                                <progress value={item.count} max={max} aria-label={`${stage} ${item.count} 单`} />
                                <strong>{`${stage} · ${item.count}`}</strong>
                              </div>
                            )
                          })}
                        </div>
                      ) : <EmptyLine>当前范围没有商机阶段记录。</EmptyLine>}
                    </div>
                  </div>
                )}
                <footer className="overview-panel-foot"><span>{formatTime(data.sources.crm?.as_of)}</span><span>客户、线索与商机</span></footer>
              </section>
            </div>

            <div className="overview-detail-grid">
              <section className="overview-panel overview-compact-panel" data-testid="workspace-trend-panel">
                <div className="overview-panel-head"><div><p className="overview-panel-kicker">智能体</p><h3>任务状态</h3></div><Button type="text" size="small" onClick={() => go('tasks')}>全部任务</Button></div>
                {!tasksOk ? <SourceError error={tasksError} /> : taskPhase === 'ready' ? (
                  <div className="overview-bars">
                    {Object.entries(data.tasks.by_status || {}).map(([status, count]) => {
                      const total = Math.max(1, data.tasks.total || 0)
                      return (
                        <div className="overview-bar-row" key={status}>
                          <span>{status}</span><progress value={count} max={total} aria-label={`${status} ${count}`} /><strong>{status} · {count}</strong>
                        </div>
                      )
                    })}
                  </div>
                ) : <EmptyLine>当前范围没有智能体任务。</EmptyLine>}
              </section>

              <section className="overview-panel overview-compact-panel" data-testid="workspace-approvals-panel">
                <div className="overview-panel-head"><div><p className="overview-panel-kicker">合同与回款</p><h3>待审批</h3></div><Button type="text" size="small" onClick={() => go('approvals')}>审批中心</Button></div>
                {!approvalsOk ? <SourceError error={data.sources.approvals.error} /> : (data.approvals.recent || []).length > 0 ? (
                  <ul className="overview-list">
                    {(data.approvals.recent || []).map((item) => (
                      <li key={item.id}><span>{item.task_title || `审批 #${item.id}`}</span><StatusText>{item.status}</StatusText></li>
                    ))}
                  </ul>
                ) : <EmptyLine>当前范围没有待审批事项。</EmptyLine>}
              </section>

              <section className="overview-panel overview-compact-panel" data-testid="workspace-activity-panel">
                <div className="overview-panel-head"><div><p className="overview-panel-kicker">最近变化</p><h3>业务动态</h3></div></div>
                {!tasksOk ? <SourceError error={tasksError} /> : !crmOk ? <SourceError error={crmError || undefined} /> : (
                  ((data.tasks.recent || []).length + (data.crm?.recent_activities || []).length) > 0 ? (
                    <ul className="overview-list">
                      {(data.tasks.recent || []).slice(0, 3).map((item) => (
                        <li key={item.task_id}><span>{item.title}</span><StatusText>{item.status}</StatusText></li>
                      ))}
                      {(data.crm?.recent_activities || []).slice(0, 3).map((item) => (
                        <li key={item.id}><span>{item.subject}</span><StatusText>{item.type}</StatusText></li>
                      ))}
                    </ul>
                  ) : <EmptyLine>当前范围没有最近业务动态。</EmptyLine>
                )}
              </section>
            </div>

                <div className="overview-trust-note"><SafetyCertificateOutlined className="overview-trust-icon" /><span>写操作继续经过权限、审批与执行复核；此处的数字只反映当前账号可见范围。</span></div>
          </>
        ) : null}
      </div>
    </div>
  )
}

function StatusText({ children }: { children: string }) {
  return <span className="overview-status">{children}</span>
}
