/** M13：任务动作审批与业务审批合并的审批中心。 */
import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { Alert, App, Button, Card, Space, Table, Tabs, Tag } from 'antd'
import { decideBusinessApproval, getBusinessApproval, listBusinessApprovals, withdrawBusinessApproval, type BusinessApproval } from '../../api/approvals'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'
import WorkforceView from '../WorkforceView'

type Kind = 'inbox' | 'initiated' | 'processed'

function BusinessList({ kind }: { kind: Kind }) {
  const { message } = App.useApp()
  const [rows, setRows] = useState<BusinessApproval[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const load = useCallback(async () => { setLoading(true); try { setRows((await listBusinessApprovals(kind)).items); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setRows([]) } finally { setLoading(false) } }, [kind])
  useEffect(() => { void load() }, [load])
  // ⭐ 2026-12-21 评审修复: 走共享判定 fetchPhase (取不到 ≠ 没有), 不再登记豁免。
  const phase = fetchPhase({ loading, error, count: rows.length })
  return <>{phase === 'error' && <Alert type="error" showIcon message="业务审批取不到" description={error} />}<Table<BusinessApproval> rowKey="id" size="small" loading={loading} dataSource={rows} pagination={false} columns={[
    { title: '标题', dataIndex: 'title' }, { title: '类型', dataIndex: 'subject_type' }, { title: '状态', dataIndex: 'status', render: (v: string) => <Tag>{v}</Tag> },
    { title: '操作', render: (_: unknown, row: BusinessApproval) => kind === 'inbox' && row.status === 'pending' ? <Space><Button size="small" type="primary" onClick={async () => { try { await decideBusinessApproval(row.id, true); message.success('已通过'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>通过</Button><Button size="small" danger onClick={async () => { try { await decideBusinessApproval(row.id, false, '拒绝'); message.success('已拒绝'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>拒绝</Button></Space> : kind === 'initiated' && row.status === 'pending' ? <Button size="small" onClick={async () => { try { await withdrawBusinessApproval(row.id); message.success('已撤回'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>撤回</Button> : null },
  ]} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : loading ? '加载中…' : '暂无业务审批' }} /></>
}

export default function ApprovalsPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const suffix = location.pathname.endsWith('/initiated') ? 'initiated' : location.pathname.endsWith('/processed') ? 'processed' : 'inbox'
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">审批中心</h2><p className="ops-page-subtitle">任务动作审批与通用业务审批在同一入口处理。</p></div></header>
    <Tabs activeKey={suffix === 'inbox' ? 'inbox' : suffix} onChange={(key) => navigate(key === 'inbox' ? '/approvals/inbox' : `/approvals/${key}`)} items={[
      { key: 'inbox', label: '我的待审批', children: <><BusinessList kind="inbox" /><Card size="small" title="任务动作审批"><WorkforceView initialTab="approvals" /></Card></> },
      { key: 'initiated', label: '我发起的', children: <BusinessList kind="initiated" /> },
      { key: 'processed', label: '我已处理的', children: <BusinessList kind="processed" /> },
    ]} /></div></div>
}

export function ApprovalDetailPage() {
  const { id = '' } = useParams()
  const { message } = App.useApp()
  const [item, setItem] = useState<BusinessApproval | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { setItem(await getBusinessApproval(id)); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)) } }, [id])
  useEffect(() => { void load() }, [load])
  // ⭐ 2026-12-21 评审修复: 决定后重新拉详情 (decide 返回体不含 actions,
  //   之前拿返回值整体替换 item 会把操作时间线清空)。
  const decide = async (approve: boolean) => {
    if (!item) return
    try {
      await decideBusinessApproval(item.id, approve, approve ? '' : '拒绝')
      message.success(approve ? '已通过' : '已拒绝')
      await load()
    } catch (e) { message.error(e instanceof Error ? e.message : String(e)) }
  }
  if (error) return <Alert type="error" showIcon message="审批详情取不到" description={error} />
  if (!item) return <Card loading />
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><h2 className="ops-page-title">审批详情 · {item.title}</h2></header><Card title="摘要"><p>状态：{item.status}</p><p>业务：{item.subject_type} / {item.subject_id}</p><p>申请人：{item.applicant_user_id}</p>{item.status === 'pending' && <Space><Button type="primary" onClick={() => void decide(true)}>通过</Button><Button danger onClick={() => void decide(false)}>拒绝</Button></Space>}</Card><Card title="操作时间线">{(item.actions || []).map((action) => <div key={action.id}>{action.created_at} · {action.actor_user_id} · {action.action}</div>)}</Card></div></div>
}
