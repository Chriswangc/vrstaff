/**
 * CrmPages.tsx — CRM 七个资源的列表页与通用编辑弹窗
 *
 * 页面共用同一取数/分页/错误态模板；资源差异只由字段配置声明。
 */

import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Modal, Pagination, Select, Space, Table } from 'antd'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import {
  claimFromPool,
  convertLead,
  createCrm,
  deleteCrm,
  listCrm,
  moveOpportunity,
  releaseToPool,
  updateCrm,
  type CrmRecord,
  type CrmResource,
} from '../../api/crm'

interface FieldDef { name: string; label: string; type?: 'text' | 'number' | 'textarea' | 'select' | 'date'; options?: Array<{ label: string; value: string }>; required?: boolean }
interface ResourceDef { title: string; resource: CrmResource; fields: FieldDef[]; columns: string[] }

const OPT_STATUS_LEAD = ['NEW', 'ASSIGNED', 'FOLLOWING', 'QUALIFIED', 'INVALID'].map((v) => ({ label: v, value: v }))
const OPT_STAGE = ['QUALIFICATION', 'PROPOSAL', 'NEGOTIATION', 'WON', 'LOST'].map((v) => ({ label: v, value: v }))

const DEFS: Record<string, ResourceDef> = {
  leads: { title: '线索管理', resource: 'leads', columns: ['name', 'company', 'status', 'phone', 'owner_user_id'], fields: [
    { name: 'name', label: '线索名称', required: true }, { name: 'company', label: '公司' }, { name: 'contact_name', label: '联系人' },
    { name: 'phone', label: '手机号' }, { name: 'email', label: '邮箱' }, { name: 'source', label: '来源' },
  ] },
  customers: { title: '客户管理', resource: 'customers', columns: ['name', 'industry', 'level', 'status', 'phone', 'owner_user_id'], fields: [
    { name: 'name', label: '客户名称', required: true }, { name: 'industry', label: '行业' }, { name: 'phone', label: '手机号' }, { name: 'email', label: '邮箱' }, { name: 'address', label: '地址' },
  ] },
  contacts: { title: '联系人', resource: 'contacts', columns: ['name', 'customer_id', 'title', 'phone', 'email'], fields: [
    { name: 'name', label: '姓名', required: true }, { name: 'customer_id', label: '客户 ID' }, { name: 'title', label: '职务' }, { name: 'phone', label: '手机号' }, { name: 'email', label: '邮箱' },
  ] },
  activities: { title: '跟进记录', resource: 'activities', columns: ['subject', 'customer_id', 'type', 'occurred_at', 'owner_user_id'], fields: [
    { name: 'subject', label: '主题', required: true }, { name: 'customer_id', label: '客户 ID' }, { name: 'type', label: '类型' }, { name: 'content', label: '内容', type: 'textarea' },
  ] },
  opportunities: { title: '商机管理', resource: 'opportunities', columns: ['name', 'customer_id', 'stage', 'amount', 'currency', 'expected_close_date'], fields: [
    { name: 'name', label: '商机名称', required: true }, { name: 'customer_id', label: '客户 ID' }, { name: 'amount', label: '金额', type: 'number' }, { name: 'currency', label: '币种', type: 'select', options: ['CNY', 'USD', 'EUR'].map((v) => ({ label: v, value: v })) },
  ] },
  tasks: { title: '任务管理', resource: 'tasks', columns: ['title', 'priority', 'status', 'due_at', 'owner_user_id'], fields: [
    { name: 'title', label: '任务标题', required: true }, { name: 'description', label: '说明', type: 'textarea' }, { name: 'priority', label: '优先级', type: 'select', options: ['low', 'medium', 'high'].map((v) => ({ label: v, value: v })) },
  ] },
}

const COL_TITLES: Record<string, string> = { name: '名称', title: '标题', company: '公司', status: '状态', stage: '阶段', phone: '手机号', email: '邮箱', owner_user_id: '负责人', customer_id: '客户', contact_name: '联系人', source: '来源', industry: '行业', level: '等级', address: '地址', type: '类型', amount: '金额', currency: '币种', expected_close_date: '预计成交', subject: '主题', occurred_at: '跟进时间', description: '说明', priority: '优先级', due_at: '截止时间', job_title: '职务' }

function CrmListPage({ kind }: { kind: keyof typeof DEFS }) {
  const def = DEFS[kind]
  const { message, modal } = App.useApp()
  const [items, setItems] = useState<CrmRecord[]>(() => [])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<CrmRecord | null>(null)
  const [form] = Form.useForm()

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const res = await listCrm(def.resource, { page, page_size: 20, query: query.trim() || undefined })
      setItems(res.items); setTotal(res.total)
    } catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); setItems([]); setTotal(0) }
    finally { setLoading(false) }
  }, [def.resource, page, query])
  useEffect(() => { void load() }, [load])

  const openCreate = () => { setEditing(null); form.resetFields(); setOpen(true) }
  const openEdit = (row: CrmRecord) => { setEditing(row); form.setFieldsValue(row); setOpen(true) }
  const submit = async () => {
    const values = await form.validateFields()
    try {
      if (editing) await updateCrm(def.resource, editing.id, values)
      else await createCrm(def.resource, values)
      message.success(editing ? '已更新' : '已创建'); setOpen(false); await load()
    } catch (cause) { message.error(cause instanceof Error ? cause.message : String(cause)) }
  }
  const remove = (row: CrmRecord) => modal.confirm({ title: `删除${def.title}记录`, content: `确认删除「${String(row.name ?? row.title ?? row.id)}」？`, okType: 'danger', onOk: async () => { await deleteCrm(def.resource, row.id); message.success('已删除'); await load() } })
  const actionNode = (row: CrmRecord) => (
    <Space size="small">
      <Button size="small" onClick={() => openEdit(row)}>编辑</Button>
      {def.resource === 'leads' && row.status === 'QUALIFIED' && <Button size="small" onClick={async () => { await convertLead(row.id); message.success('已转化客户与商机'); await load() }}>转化</Button>}
      {def.resource === 'leads' && <Select size="small" className="fe-select-cap" placeholder="推进状态" options={OPT_STATUS_LEAD} onChange={async (value) => { try { await updateCrm('leads', row.id, { status: value }); message.success('状态已更新'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }} />}
      {def.resource === 'opportunities' && <Select size="small" className="fe-select-cap" placeholder="推进阶段" options={OPT_STAGE} onChange={async (value) => { try { await moveOpportunity(row.id, value); message.success('阶段已更新'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }} />}
      {(def.resource === 'customers' || def.resource === 'leads') && <Button size="small" onClick={() => modal.confirm({ title: '释放到公海', content: <Input id="pool-reason" placeholder="释放原因" onChange={(e) => { (window as unknown as { __poolReason?: string }).__poolReason = e.target.value }} />, onOk: async () => { try { const reason = (window as unknown as { __poolReason?: string }).__poolReason || ''; await releaseToPool(def.resource as 'customers' | 'leads', row.id, reason); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)); throw e } } })}>释放</Button>}
      <Button danger size="small" onClick={() => remove(row)}>删除</Button>
    </Space>
  )
  const columns = [
    ...def.columns.map((key) => ({ title: COL_TITLES[key] || key, dataIndex: key, key, ellipsis: true })),
    { title: '操作', key: 'actions', render: (_: unknown, row: CrmRecord) => actionNode(row) },
  ]
  return (
    <div className="ops-page"><div className="ops-page-inner">
      <header className="ops-page-head"><div><h2 className="ops-page-title">{def.title}</h2><p className="ops-page-subtitle">共 {total} 条 · 支持搜索、分页与受控写操作</p></div><Space><Button icon={<ReloadOutlined />} onClick={() => void load()}>刷新</Button><Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建</Button></Space></header>
      <div className="ops-card"><Space><Input.Search className="fe-input-cap" placeholder="搜索名称" allowClear onSearch={(value) => { setPage(1); setQuery(value) }} /><span className="ops-muted">第 {page} 页</span></Space></div>
      {error && <Alert type="error" showIcon message="列表取不到" description={error} />}
      <div className="ops-card"><Table<CrmRecord> rowKey="id" size="small" loading={loading} dataSource={items} columns={columns} pagination={false} scroll={{ x: 'max-content' }} locale={{ emptyText: loading ? '加载中…' : '暂无记录' }} /><Pagination current={page} pageSize={20} total={total} showSizeChanger={false} onChange={setPage} /></div>
      <Modal open={open} title={editing ? `编辑${def.title}` : `新建${def.title}`} onOk={() => void submit()} onCancel={() => setOpen(false)} destroyOnHidden>
        <Form form={form} layout="vertical">{def.fields.map((field) => <Form.Item key={field.name} name={field.name} label={field.label} rules={field.required ? [{ required: true, message: `请输入${field.label}` }] : undefined}>{field.type === 'number' ? <InputNumber /> : field.type === 'textarea' ? <Input.TextArea rows={3} /> : field.type === 'select' ? <Select options={field.options} /> : <Input />}</Form.Item>)}</Form>
      </Modal>
    </div></div>
  )
}

export function LeadsPage() { return <CrmListPage kind="leads" /> }
export function CustomersPage() { return <CrmListPage kind="customers" /> }
export function ContactsPage() { return <CrmListPage kind="contacts" /> }
export function ActivitiesPage() { return <CrmListPage kind="activities" /> }
export function OpportunitiesPage() { return <CrmListPage kind="opportunities" /> }
export function CrmTasksPage() { return <CrmListPage kind="tasks" /> }

export function CrmLifecyclePage() {
  const { message } = App.useApp()
  const [items, setItems] = useState<CrmRecord[]>([])
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { const res = await listCrm('customers' as CrmResource, { page: 1, page_size: 100, include_pool: true } as never); setItems(res.items); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setItems([]) } }, [])
  useEffect(() => { void load() }, [load])
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">公海与去重</h2><p className="ops-page-subtitle">认领公海客户；重复组由后端按规范化名称计算。</p></div></header>{error ? <Alert type="error" showIcon message="公海取不到" description={error} /> : <div className="ops-card"><Table rowKey="id" size="small" dataSource={items} pagination={false} columns={[{ title: '名称', dataIndex: 'name' }, { title: '释放原因', dataIndex: 'pool_reason' }, { title: '操作', render: (_: unknown, row: CrmRecord) => <Button size="small" onClick={async () => { await claimFromPool('customers', row.id); message.success('已认领'); await load() }}>认领</Button> }]} locale={{ emptyText: '公海暂无客户' }} /></div>}</div></div>
}
