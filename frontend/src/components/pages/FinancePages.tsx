/** M14：报价 / 合同 / 回款管理页。 */
import { useCallback, useEffect, useState } from 'react'
import { App, Button, Form, Input, InputNumber, Modal, Space, Table } from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import { createFinance, deleteFinance, listFinance, submitFinance, type FinanceRecord } from '../../api/finance'

type Kind = 'quotes' | 'contracts' | 'payments'
const TITLES: Record<Kind, string> = { quotes: '报价管理', contracts: '合同管理', payments: '回款管理' }

export function FinancePage({ kind }: { kind: Kind }) {
  const { message, modal } = App.useApp()
  const [rows, setRows] = useState<FinanceRecord[]>([])
  const [loading, setLoading] = useState(false)
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const load = useCallback(async () => { setLoading(true); try { setRows((await listFinance(kind)).items) } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } finally { setLoading(false) } }, [kind, message])
  useEffect(() => { void load() }, [load])
  const submit = async () => { const values = await form.validateFields(); try { await createFinance(kind, values); message.success('已创建'); setOpen(false); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }
  const columns = [
    { title: '编号', dataIndex: kind === 'quotes' ? 'quote_no' : kind === 'contracts' ? 'contract_no' : 'id' },
    ...(kind === 'payments' ? [{ title: '合同', dataIndex: 'contract_id' }, { title: '金额', dataIndex: 'amount' }, { title: '状态', dataIndex: 'status' }] : [{ title: '标题', dataIndex: 'title' }, { title: '金额', dataIndex: 'amount' }, { title: '状态', dataIndex: 'status' }]),
    { title: '操作', key: 'actions', render: (_: unknown, row: FinanceRecord) => <Space>{kind !== 'payments' && row.status === 'draft' && <Button size="small" onClick={async () => { try { const out = await submitFinance(kind, row.id); message.success(`已提交审批 ${out.approval_id}`); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>提交审批</Button>}<Button danger size="small" onClick={() => modal.confirm({ title: kind === 'payments' ? '作废回款' : '删除记录', okType: 'danger', onOk: async () => { await deleteFinance(kind, row.id); await load() } })}>{kind === 'payments' ? '作废' : '删除'}</Button></Space> },
  ]
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">{TITLES[kind]}</h2><p className="ops-page-subtitle">金额两位小数；审批通过前不能登记回款。</p></div><Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); setOpen(true) }}>新建</Button></header><div className="ops-card"><Table<FinanceRecord> rowKey="id" size="small" loading={loading} dataSource={rows} columns={columns} pagination={false} locale={{ emptyText: loading ? '加载中…' : '暂无记录' }} /></div>
    <Modal open={open} title={`新建${TITLES[kind]}`} onOk={() => void submit()} onCancel={() => setOpen(false)} destroyOnHidden><Form form={form} layout="vertical">
      {kind === 'payments' ? <><Form.Item name="contract_id" label="合同 ID" rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="amount" label="金额" rules={[{ required: true }]}><InputNumber /></Form.Item><Form.Item name="note" label="说明"><Input /></Form.Item></> : <><Form.Item name="title" label="标题" rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="amount" label="金额" rules={[{ required: true }]}><InputNumber /></Form.Item><Form.Item name="customer_id" label="客户 ID"><Input /></Form.Item></>}
    </Form></Modal></div></div>
}
export function QuotesPage() { return <FinancePage kind="quotes" /> }
export function ContractsPage() { return <FinancePage kind="contracts" /> }
export function PaymentsPage() { return <FinancePage kind="payments" /> }
