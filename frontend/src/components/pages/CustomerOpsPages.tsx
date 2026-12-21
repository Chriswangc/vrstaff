/** M16：客户运营三页。 */
import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Form, Input, Modal, Pagination, Space, Table } from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import { createOps, listOps, ticketToWorkOrder, type OpsRecord } from '../../api/customerOps'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'
type Path = 'service/tickets' | 'deliveries' | 'customer-success'
const TITLES: Record<Path, string> = { 'service/tickets': '服务工单', deliveries: '交付项目', 'customer-success': '客户成功与续约' }
export function CustomerOpsPage({ path }: { path: Path }) {
  const { message } = App.useApp()
  const [rows, setRows] = useState<OpsRecord[]>([]); const [total, setTotal] = useState(0); const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false); const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false); const [form] = Form.useForm()
  const load = useCallback(async () => {
    setLoading(true)
    try { const res = await listOps(path, page); setRows(res.items); setTotal(res.total); setError(null) }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); setRows([]); setTotal(0) }
    finally { setLoading(false) }
  }, [path, page])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ loading, error, count: rows.length })
  const submit = async () => { const values = await form.validateFields(); try { await createOps(path, values); setOpen(false); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">{TITLES[path]}</h2><p className="ops-page-subtitle">按数据范围过滤，仅展示本人可访问记录。</p></div><Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); setOpen(true) }}>新建</Button></header>
    {phase === 'error' && <Alert type="error" showIcon message="列表取不到" description={error} />}
    <div className="ops-card"><Table<OpsRecord> rowKey="id" size="small" loading={loading} dataSource={rows} pagination={false} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : loading ? '加载中…' : '暂无记录' }} columns={[
      { title: '编号/名称', render: (_: unknown, row: OpsRecord) => String(row.ticket_no || row.title || row.id) }, { title: '客户', dataIndex: 'customer_id' }, { title: '状态', dataIndex: 'status' }, { title: '操作', render: (_: unknown, row: OpsRecord) => path === 'service/tickets' ? <Button size="small" onClick={async () => { try { await ticketToWorkOrder(row.id); message.info('已提交检修工单动作'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>发起检修工单</Button> : null },
    ]} /><Pagination current={page} pageSize={20} total={total} showSizeChanger={false} onChange={setPage} /></div>
    <Modal open={open} title={`新建${TITLES[path]}`} onOk={() => void submit()} onCancel={() => setOpen(false)} destroyOnHidden><Form form={form} layout="vertical"><Form.Item name="title" label="标题" rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="customer_id" label="客户 ID"><Input /></Form.Item>{path === 'service/tickets' && <Form.Item name="asset_no" label="设备编号"><Input placeholder="EQ-0001" /></Form.Item>}{path === 'service/tickets' && <><Form.Item name="description" label="说明"><Input.TextArea /></Form.Item><Form.Item name="priority" label="优先级" initialValue="P2"><Input /></Form.Item></>}</Form></Modal></div></div>
}
export function ServiceTicketsPage() { return <CustomerOpsPage path="service/tickets" /> }
export function DeliveriesPage() { return <CustomerOpsPage path="deliveries" /> }
export function CustomerSuccessPage() { return <CustomerOpsPage path="customer-success" /> }
