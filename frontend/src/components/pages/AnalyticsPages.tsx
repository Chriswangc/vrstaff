/** M17/M18：统一经营看板与图谱同步页。 */
import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Col, Progress, Row, Space, Statistic, Table } from 'antd'
import { getBusinessOverview, graphRebuild, graphReconcile, graphRetry, graphStatus, type BusinessOverview } from '../../api/analytics'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'

export function BusinessOverviewPage() {
  const [data, setData] = useState<BusinessOverview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    try {
      setData(await getBusinessOverview())
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])
  useEffect(() => { void load() }, [load])
  if (error) return <div className="ops-page"><div className="ops-page-inner"><Alert type="error" showIcon message="经营看板取不到" description={error} /></div></div>
  if (!data) return <div className="ops-page"><div className="ops-page-inner"><Card loading /></div></div>
  const labels: Record<string, string> = { customers: '客户资产', leads_pending: '待跟进线索', opportunities_open: '进行中商机', opportunity_amount: '进行中金额', won_amount: '已成交金额', contracts_approved: '已通过合同', payments_posted: '已回款', tickets_open: '未关闭服务工单', deliveries_active: '进行中交付' }
  const amount = (key: string) => new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', maximumFractionDigits: 0 }).format(Number(data.metrics[key] ?? 0))
  const major = [
    { key: 'customers', label: '客户资产', value: String(data.metrics.customers ?? 0), note: '当前范围内可经营的客户' },
    { key: 'opportunity_amount', label: '进行中商机金额', value: amount('opportunity_amount'), note: String(data.metrics.opportunities_open ?? 0) + ' 个进行中商机' },
    { key: 'payments_posted', label: '已回款', value: amount('payments_posted'), note: '已入账的回款记录' },
  ]
  const remaining = Object.entries(data.metrics).filter(([key]) => !major.some((item) => item.key === key))
  const activityName: Record<string, string> = { call: '电话', visit: '拜访', email: '邮件', meeting: '会议' }
  return <div className="ops-page analytics-page"><div className="ops-page-inner analytics-inner">
    <header className="analytics-heading">
      <div>
        <p className="analytics-eyebrow">客户经营 <span aria-hidden="true">/</span> 统一经营看板</p>
        <h2 className="overview-title">统一经营看板</h2>
        <p className="overview-subtitle">客户、商机、合同与回款按同一数据范围汇总。</p>
      </div>
      <Button onClick={() => void load()}>刷新</Button>
    </header>
    {data.perspective_narrowed && <Alert type="warning" showIcon message="请求视角超过你的最大范围，已自动收窄" />}
    <section className="analytics-major" aria-label="核心经营指标">
      {major.map((item) => <article className="analytics-major-card" key={item.key}><span>{item.label}</span><strong>{item.value}</strong><small>{item.note}</small></article>)}
    </section>
    <div className="analytics-layout">
      <section className="analytics-panel">
        <div className="analytics-panel-head"><div><p className="overview-panel-kicker">经营结构</p><h3>业务进展</h3></div><span>{remaining.length} 项指标</span></div>
        {remaining.length > 0 ? <dl className="analytics-metric-list">{remaining.map(([key, value]) => <div key={key}><dt>{labels[key] || key}</dt><dd>{key.includes('amount') || key === 'payments_posted' ? amount(key) : value}</dd></div>)}</dl> : <p className="overview-empty">当前范围没有更多经营指标。</p>}
      </section>
      <section className="analytics-panel">
        <div className="analytics-panel-head"><div><p className="overview-panel-kicker">最近变化</p><h3>业务动态</h3></div><span>{data.recent_activities.length} 条</span></div>
        {data.recent_activities.length > 0 ? <ol className="analytics-activity-list">{data.recent_activities.map((item, index) => <li key={item.id}><span className="analytics-activity-index">{String(index + 1).padStart(2, '0')}</span><strong>{item.subject}</strong><small>{activityName[item.type] || item.type}</small></li>)}</ol> : <p className="overview-empty">当前范围没有最近业务动态。</p>}
      </section>
    </div>
  </div></div>
}

export function GraphSyncPage() {
  const { message } = App.useApp(); const [status, setStatus] = useState<{ counts: Record<string, number>; items: Array<{ id: number; aggregate_type: string; status: string; last_error?: string }> } | null>(null); const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { setStatus(await graphStatus()); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)) } }, [])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ error, count: status?.items.length ?? 0 })
  const run = async (fn: () => Promise<unknown>) => { try { const result = await fn(); message.success(JSON.stringify(result)); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">图谱同步</h2><p className="ops-page-subtitle">Outbox 重试、全量重建与计数对账。</p></div><Space><Button onClick={() => void run(graphRetry)}>重试失败项</Button><Button onClick={() => void run(graphRebuild)}>全量重建</Button><Button type="primary" onClick={() => void run(graphReconcile)}>对账</Button></Space></header>{phase === 'error' && <Alert type="error" showIcon message="Neo4j 不可用" description={error} />}{status && <><Row gutter={[16, 16]}>{Object.entries(status.counts).map(([key, value]) => <Col span={8} key={key}><Card><Statistic title={key} value={value} /></Card></Col>)}</Row><div className="ops-card"><Table rowKey="id" size="small" dataSource={status.items} pagination={false} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : '暂无同步事件' }} columns={[{ title: 'ID', dataIndex: 'id' }, { title: '类型', dataIndex: 'aggregate_type' }, { title: '状态', dataIndex: 'status' }, { title: '最后错误', dataIndex: 'last_error' }]} /></div></>}</div></div>
}
