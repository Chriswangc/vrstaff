/** M17/M18：统一经营看板与图谱同步页。 */
import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Col, Progress, Row, Space, Statistic, Table } from 'antd'
import { getBusinessOverview, graphRebuild, graphReconcile, graphRetry, graphStatus, type BusinessOverview } from '../../api/analytics'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'

export function BusinessOverviewPage() {
  const [data, setData] = useState<BusinessOverview | null>(null); const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { setData(await getBusinessOverview()); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)) } }, [])
  useEffect(() => { void load() }, [load])
  if (error) return <Alert type="error" showIcon message="经营看板取不到" description={error} />
  if (!data) return <Card loading />
  const labels: Record<string, string> = { customers: '客户资产', leads_pending: '待跟进线索', opportunities_open: '进行中商机', opportunity_amount: '进行中金额', won_amount: '已成交金额', contracts_approved: '已通过合同', payments_posted: '已回款', tickets_open: '未关闭服务工单', deliveries_active: '进行中交付' }
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">统一经营看板</h2><p className="ops-page-subtitle">KPI 与各业务列表同源；切换视角会改变统计范围。</p></div>{data.perspective_narrowed && <Alert type="warning" showIcon message="请求视角超过你的最大范围，已自动收窄" />}</header><Row gutter={[16, 16]}>{Object.entries(data.metrics).map(([key, value]) => <Col xs={24} sm={12} lg={8} xl={6} key={key}><Card size="small"><Statistic title={labels[key] || key} value={value} precision={key.includes('amount') || key === 'payments_posted' ? 2 : 0} /></Card></Col>)}</Row><Card title="最近动态"><ul className="workspace-status-list">{data.recent_activities.map((item) => <li key={item.id}><span>{item.subject}</span><strong>{item.type}</strong></li>)}</ul></Card></div></div>
}

export function GraphSyncPage() {
  const { message } = App.useApp(); const [status, setStatus] = useState<{ counts: Record<string, number>; items: Array<{ id: number; aggregate_type: string; status: string; last_error?: string }> } | null>(null); const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { setStatus(await graphStatus()); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)) } }, [])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ error, count: status?.items.length ?? 0 })
  const run = async (fn: () => Promise<unknown>) => { try { const result = await fn(); message.success(JSON.stringify(result)); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">图谱同步</h2><p className="ops-page-subtitle">Outbox 重试、全量重建与计数对账。</p></div><Space><Button onClick={() => void run(graphRetry)}>重试失败项</Button><Button onClick={() => void run(graphRebuild)}>全量重建</Button><Button type="primary" onClick={() => void run(graphReconcile)}>对账</Button></Space></header>{phase === 'error' && <Alert type="error" showIcon message="Neo4j 不可用" description={error} />}{status && <><Row gutter={[16, 16]}>{Object.entries(status.counts).map(([key, value]) => <Col span={8} key={key}><Card><Statistic title={key} value={value} /></Card></Col>)}</Row><div className="ops-card"><Table rowKey="id" size="small" dataSource={status.items} pagination={false} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : '暂无同步事件' }} columns={[{ title: 'ID', dataIndex: 'id' }, { title: '类型', dataIndex: 'aggregate_type' }, { title: '状态', dataIndex: 'status' }, { title: '最后错误', dataIndex: 'last_error' }]} /></div></>}</div></div>
}
