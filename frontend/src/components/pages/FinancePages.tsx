/** M14：报价 / 合同 / 回款列表与详情、修订、合同设备清单。 */

import { useCallback, useEffect, useState } from 'react'
import { App, Button, Descriptions, Drawer, Empty, Form, Input, InputNumber, List, Modal, Pagination, Space, Table, Tabs } from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import {
  addContractItem,
  createFinance,
  deleteFinance,
  listContractItems,
  listFinance,
  listFinanceRevisions,
  removeContractItem,
  submitFinance,
  type FinanceRecord,
} from '../../api/finance'
import { useDrawerEscape } from '../../hooks/useDrawerEscape'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'

type Kind = 'quotes' | 'contracts' | 'payments'
const TITLES: Record<Kind, string> = { quotes: '报价管理', contracts: '合同管理', payments: '回款管理' }

function FinanceDetailDrawer({ kind, record, onClose }: { kind: Kind; record: FinanceRecord | null; onClose: () => void }) {
  useDrawerEscape(!!record, onClose)
  const [revisions, setRevisions] = useState<Array<{ id: number; revision: number; created_at: string; snapshot: Record<string, unknown> }>>([])
  const [items, setItems] = useState<Array<{ id: string; asset_no: string; description: string }>>([])
  const [payments, setPayments] = useState<FinanceRecord[]>([])
  const [assetNo, setAssetNo] = useState('')
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!record) return
    setError(null)
    try {
      if (kind !== 'payments') {
        setRevisions((await listFinanceRevisions(kind, record.id)).items)
      }
      if (kind === 'contracts') {
        setItems((await listContractItems(record.id)).items)
        // ⭐ 2026-12-21 评审修复: 让后端按 contract_id 筛回款 (page_size 100), 不再拿全局首页硬筛。
        setPayments((await listFinance('payments', 1, { contractId: record.id, pageSize: 100 })).items)
      }
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    }
  }, [kind, record])
  useEffect(() => { void load() }, [load])

  const attach = async () => {
    if (!record || !assetNo.trim()) return
    try { await addContractItem(record.id, assetNo.trim()); setAssetNo(''); await load() }
    catch (cause: unknown) { setError(cause instanceof Error ? cause.message : String(cause)) }
  }

  const tabs = [
    { key: 'overview', label: '概览', children: record ? <Descriptions bordered size="small" column={2}><Descriptions.Item label="标题">{String(record.title ?? record.id)}</Descriptions.Item><Descriptions.Item label="状态">{String(record.status)}</Descriptions.Item><Descriptions.Item label="金额">{String(record.amount ?? '')}</Descriptions.Item><Descriptions.Item label="币种">{String(record.currency ?? 'CNY')}</Descriptions.Item><Descriptions.Item label="版本">{String(record.revision ?? 1)}</Descriptions.Item><Descriptions.Item label="客户">{String(record.customer_id ?? '')}</Descriptions.Item></Descriptions> : null },
    ...(kind !== 'payments' ? [{ key: 'revisions', label: '修订历史', children: revisions.length ? <List size="small" dataSource={revisions} renderItem={(item) => <List.Item>v{item.revision} · {item.created_at} · {item.snapshot.title ? String(item.snapshot.title) : ''}</List.Item>} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无修订快照" /> }] : []),
    ...(kind === 'contracts' ? [{ key: 'items', label: '设备清单', children: <><Space><Input value={assetNo} onChange={(event) => setAssetNo(event.target.value)} placeholder="EQ-0001" className="fe-input-cap" /><Button onClick={() => void attach()}>添加设备</Button></Space><List size="small" dataSource={items} renderItem={(item) => <List.Item actions={[<Button key="remove" size="small" danger onClick={async () => { await removeContractItem(record?.id || '', item.id); await load() }}>移除</Button>]}>{item.asset_no} · {item.description}</List.Item>} locale={{ emptyText: '暂无设备清单' }} /></> }] : []),
    ...(kind === 'contracts' ? [{ key: 'payments', label: '回款', children: payments.length ? <List size="small" dataSource={payments} renderItem={(item) => <List.Item>{String(item.id)} · {String(item.amount)} · {String(item.status)}</List.Item>} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无回款" /> }] : []),
  ]

  return <Drawer open={!!record} onClose={onClose} width="min(880px, 100vw)" mask={false} autoFocus={false} title={record ? `${TITLES[kind]}详情 · ${String(record.title ?? record.id)}` : ''} data-testid="finance-detail-drawer">
    {error && <div role="alert">{error}</div>}
    {record && <Tabs items={tabs} />}
  </Drawer>
}

export function FinancePage({ kind }: { kind: Kind }) {
  const { message, modal } = App.useApp()
  const [rows, setRows] = useState<FinanceRecord[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState<FinanceRecord | null>(null)
  const [form] = Form.useForm()
  const load = useCallback(async () => {
    setLoading(true)
    try { const res = await listFinance(kind, page); setRows(res.items); setTotal(res.total); setError(null) }
    catch (cause: unknown) { setError(cause instanceof Error ? cause.message : String(cause)); setRows([]); setTotal(0) }
    finally { setLoading(false) }
  }, [kind, page])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ loading, error, count: rows.length })
  const submit = async () => {
    const values = await form.validateFields()
    try { await createFinance(kind, values); message.success('已创建'); setOpen(false); await load() }
    catch (cause: unknown) { message.error(cause instanceof Error ? cause.message : String(cause)) }
  }
  const columns = [
    { title: '编号', dataIndex: kind === 'quotes' ? 'quote_no' : kind === 'contracts' ? 'contract_no' : 'id' },
    ...(kind === 'payments' ? [{ title: '合同', dataIndex: 'contract_id' }, { title: '金额', dataIndex: 'amount' }, { title: '状态', dataIndex: 'status' }] : [{ title: '标题', dataIndex: 'title' }, { title: '金额', dataIndex: 'amount' }, { title: '状态', dataIndex: 'status' }]),
    { title: '操作', key: 'actions', render: (_: unknown, row: FinanceRecord) => <Space><Button size="small" onClick={() => setDetail(row)}>详情</Button>{kind !== 'payments' && row.status === 'draft' && <Button size="small" onClick={async () => { try { const out = await submitFinance(kind, row.id); message.success(`已提交审批 ${out.approval_id}`); await load() } catch (cause: unknown) { message.error(cause instanceof Error ? cause.message : String(cause)) } }}>提交审批</Button>}<Button danger size="small" onClick={() => modal.confirm({ title: kind === 'payments' ? '作废回款' : '删除记录', okType: 'danger', onOk: async () => { await deleteFinance(kind, row.id); await load() } })}>{kind === 'payments' ? '作废' : '删除'}</Button></Space> },
  ]
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">{TITLES[kind]}</h2><p className="ops-page-subtitle">金额两位小数；审批通过前不能登记回款。</p></div><Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); setOpen(true) }}>新建</Button></header>
    {phase === 'error' && <div role="alert">{error}</div>}
    <div className="ops-card"><Table<FinanceRecord> rowKey="id" size="small" loading={loading} dataSource={rows} columns={columns} pagination={false} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : loading ? '加载中…' : '暂无记录' }} /><Pagination current={page} pageSize={20} total={total} showSizeChanger={false} onChange={setPage} /></div>
    <Modal open={open} title={`新建${TITLES[kind]}`} onOk={() => void submit()} onCancel={() => setOpen(false)} destroyOnHidden><Form form={form} layout="vertical">
      {kind === 'payments' ? <><Form.Item name="contract_id" label="合同 ID" rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="amount" label="金额" rules={[{ required: true }]}><InputNumber /></Form.Item><Form.Item name="note" label="说明"><Input /></Form.Item></> : <><Form.Item name="title" label="标题" rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="amount" label="金额" rules={[{ required: true }]}><InputNumber /></Form.Item><Form.Item name="customer_id" label="客户 ID"><Input /></Form.Item></>}
    </Form></Modal>
    <FinanceDetailDrawer kind={kind} record={detail} onClose={() => setDetail(null)} />
  </div></div>
}

export function QuotesPage() { return <FinancePage kind="quotes" /> }
export function ContractsPage() { return <FinancePage kind="contracts" /> }
export function PaymentsPage() { return <FinancePage kind="payments" /> }
