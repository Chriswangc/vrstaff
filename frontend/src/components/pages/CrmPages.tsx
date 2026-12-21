/**
 * CrmPages.tsx — CRM 七个资源的列表页与通用编辑弹窗
 *
 * 页面共用同一取数/分页/错误态模板；资源差异只由字段配置声明。
 */

import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Col, Descriptions, Drawer, Empty, Form, Input, InputNumber, List, Modal, Pagination, Row, Segmented, Select, Space, Table, Tabs, Timeline } from 'antd'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import { useDrawerEscape } from '../../hooks/useDrawerEscape'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'
import {
  claimFromPool,
  attachCustomerAsset,
  convertLead,
  createCrm,
  deleteCrm,
  listCrm,
  listCustomerAssets,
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
  const [viewMode, setViewMode] = useState<'table' | 'kanban'>('table')
  const [detail, setDetail] = useState<CrmRecord | null>(null)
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
  // ⭐ 2026-12-21 评审修复: 走共享判定 fetchPhase (取不到 ≠ 没有)。
  const phase = fetchPhase({ loading, error, count: items.length })

  // ⭐ 2026-12-21 评审修复: 释放原因存在每张弹窗自己的闭包里, 不再用 window 全局
  //   (之前上一次的原因会串到下一次, 且从不清空)。
  const openRelease = (row: CrmRecord) => {
    let reason = ''
    modal.confirm({
      title: '释放到公海',
      content: <Input id="pool-reason" placeholder="释放原因" onChange={(event) => { reason = event.target.value }} />,
      onOk: async () => {
        if (!reason.trim()) { message.error('请填写释放原因'); throw new Error('reason required') }
        try {
          await releaseToPool(def.resource as 'customers' | 'leads', row.id, reason.trim())
          message.success('已释放到公海')
          await load()
        } catch (e) { message.error(e instanceof Error ? e.message : String(e)); throw e }
      },
    })
  }

  useEffect(() => {
    if (def.resource !== 'customers' || detail) return
    const id = new URLSearchParams(window.location.search).get('detail')
    if (id) {
      const found = items.find((item) => item.id === id)
      if (found) setDetail(found)
    }
  }, [def.resource, detail, items])

  const openDetail = (row: CrmRecord) => {
    const url = new URL(window.location.href)
    url.searchParams.set('detail', row.id)
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}`)
    setDetail(row)
  }

  const closeDetail = () => {
    const url = new URL(window.location.href)
    url.searchParams.delete('detail')
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}`)
    setDetail(null)
  }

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
      {def.resource === 'customers' && <Button size="small" onClick={() => openDetail(row)}>详情</Button>}
      {def.resource === 'leads' && row.status === 'QUALIFIED' && <Button size="small" onClick={async () => { await convertLead(row.id); message.success('已转化客户与商机'); await load() }}>转化</Button>}
      {def.resource === 'leads' && <Select size="small" className="fe-select-cap" placeholder="推进状态" options={OPT_STATUS_LEAD} onChange={async (value) => { try { await updateCrm('leads', row.id, { status: value }); message.success('状态已更新'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }} />}
      {def.resource === 'opportunities' && <Select size="small" className="fe-select-cap" placeholder="推进阶段" options={OPT_STAGE} onChange={async (value) => { try { await moveOpportunity(row.id, value); message.success('阶段已更新'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }} />}
      {(def.resource === 'customers' || def.resource === 'leads') && <Button size="small" onClick={() => openRelease(row)}>释放</Button>}
      <Button danger size="small" onClick={() => remove(row)}>删除</Button>
    </Space>
  )
  const columns = [
    ...def.columns.map((key) => ({ title: COL_TITLES[key] || key, dataIndex: key, key, ellipsis: true })),
    { title: '操作', key: 'actions', render: (_: unknown, row: CrmRecord) => actionNode(row) },
  ]
  return (
    <div className="ops-page"><div className="ops-page-inner">
      <header className="ops-page-head"><div><h2 className="ops-page-title">{def.title}</h2><p className="ops-page-subtitle">共 {total} 条 · 支持搜索、分页与受控写操作</p></div><Space>{def.resource === 'opportunities' && <Segmented aria-label="商机视图" value={viewMode} options={[{ label: '列表', value: 'table' }, { label: '看板', value: 'kanban' }]} onChange={(value) => setViewMode(value as 'table' | 'kanban')} />}<Button icon={<ReloadOutlined />} onClick={() => void load()}>刷新</Button><Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新建</Button></Space></header>
      <div className="ops-card"><Space><Input.Search className="fe-input-cap" placeholder="搜索名称" allowClear onSearch={(value) => { setPage(1); setQuery(value) }} /><span className="ops-muted">第 {page} 页</span></Space></div>
      {phase === 'error' && <Alert type="error" showIcon message="列表取不到" description={error} />}
      {def.resource === 'opportunities' && viewMode === 'kanban' ? (
        <div data-testid="opportunity-kanban"><Row gutter={[12, 12]}>{OPT_STAGE.map((option) => (
          <Col xs={24} md={12} xl={8} key={option.value}><Card size="small" title={`${option.label} · ${items.filter((item) => item.stage === option.value).length}`}>
            {items.filter((item) => item.stage === option.value).map((item) => <Card key={item.id} size="small" onClick={() => openEdit(item)}><strong>{String(item.name)}</strong><div>{String(item.amount ?? 0)} {String(item.currency ?? 'CNY')}</div></Card>)}
            {phase !== 'error' && items.filter((item) => item.stage === option.value).length === 0 && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无商机" />}
          </Card></Col>
        ))}</Row></div>
      ) : <div className="ops-card"><Table<CrmRecord> rowKey="id" size="small" loading={loading} dataSource={items} columns={columns} pagination={false} scroll={{ x: 'max-content' }} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : loading ? '加载中…' : '暂无记录' }} /><Pagination current={page} pageSize={20} total={total} showSizeChanger={false} onChange={setPage} /></div>}
      <Modal open={open} title={editing ? `编辑${def.title}` : `新建${def.title}`} onOk={() => void submit()} onCancel={() => setOpen(false)} destroyOnHidden>
        <Form form={form} layout="vertical">{def.fields.map((field) => <Form.Item key={field.name} name={field.name} label={field.label} rules={field.required ? [{ required: true, message: `请输入${field.label}` }] : undefined}>{field.type === 'number' ? <InputNumber /> : field.type === 'textarea' ? <Input.TextArea rows={3} /> : field.type === 'select' ? <Select options={field.options} /> : <Input />}</Form.Item>)}</Form>
      </Modal>
      {def.resource === 'customers' && <CustomerDetailDrawer customer={detail} onClose={closeDetail} />}
    </div></div>
  )
}

export function LeadsPage() { return <CrmListPage kind="leads" /> }
export function CustomersPage() { return <CrmListPage kind="customers" /> }
export function ContactsPage() { return <CrmListPage kind="contacts" /> }
export function ActivitiesPage() { return <CrmListPage kind="activities" /> }
export function OpportunitiesPage() { return <CrmListPage kind="opportunities" /> }
export function CrmTasksPage() { return <CrmListPage kind="tasks" /> }

function CustomerDetailDrawer({ customer, onClose }: { customer: CrmRecord | null; onClose: () => void }) {
  useDrawerEscape(!!customer, onClose)
  const [activities, setActivities] = useState<CrmRecord[]>([])
  const [opportunities, setOpportunities] = useState<CrmRecord[]>([])
  const [tasks, setTasks] = useState<CrmRecord[]>([])
  const [assets, setAssets] = useState<Array<{ asset_no: string }>>([])
  const [assetNo, setAssetNo] = useState('')
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    if (!customer) return
    setError(null)
    try {
      const [followRes, oppRes, taskRes, assetRes] = await Promise.all([
        listCrm('activities', { page_size: 100 }), listCrm('opportunities', { page_size: 100 }),
        listCrm('tasks', { page_size: 100 }), listCustomerAssets(customer.id),
      ])
      setActivities(followRes.items.filter((item) => item.customer_id === customer.id))
      setOpportunities(oppRes.items.filter((item) => item.customer_id === customer.id))
      setTasks(taskRes.items.filter((item) => item.related_id === customer.id))
      setAssets(assetRes.items)
    } catch (e: unknown) { setError(e instanceof Error ? e.message : String(e)) }
  }, [customer])
  useEffect(() => { void load() }, [load])
  const attach = async () => {
    if (!customer || !assetNo.trim()) return
    try { await attachCustomerAsset(customer.id, assetNo.trim()); setAssetNo(''); await load() } catch (e: unknown) { setError(e instanceof Error ? e.message : String(e)) }
  }
  const listOrEmpty = (rows: CrmRecord[], render: (row: CrmRecord) => string) => rows.length ? <List size="small" dataSource={rows} renderItem={(row) => <List.Item>{render(row)}</List.Item>} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无记录" />
  return (
    <Drawer open={!!customer} onClose={onClose} width="min(880px, 100vw)" mask={false} autoFocus={false} title={customer ? `客户详情 · ${String(customer.name)}` : ''} data-testid="customer-detail-drawer">
      {error && <Alert type="error" showIcon message="详情数据取不到" description={error} />}
      {customer && <Tabs items={[
        { key: 'overview', label: '概览', children: <Descriptions column={2} bordered size="small"><Descriptions.Item label="名称">{String(customer.name)}</Descriptions.Item><Descriptions.Item label="行业">{String(customer.industry ?? '')}</Descriptions.Item><Descriptions.Item label="等级">{String(customer.level ?? '')}</Descriptions.Item><Descriptions.Item label="电话">{String(customer.phone ?? '')}</Descriptions.Item><Descriptions.Item label="邮箱">{String(customer.email ?? '')}</Descriptions.Item><Descriptions.Item label="地址">{String(customer.address ?? '')}</Descriptions.Item></Descriptions> },
        { key: 'activities', label: '跟进', children: listOrEmpty(activities, (row) => `${String(row.subject)} · ${String(row.occurred_at ?? '')}`) },
        { key: 'opportunities', label: '商机', children: listOrEmpty(opportunities, (row) => `${String(row.name)} · ${String(row.stage)} · ${String(row.amount)}`) },
        { key: 'tasks', label: '任务', children: listOrEmpty(tasks, (row) => `${String(row.title)} · ${String(row.status)}`) },
        { key: 'assets', label: '设备', children: <><Space><Input value={assetNo} onChange={(e) => setAssetNo(e.target.value)} placeholder="EQ-0001" className="fe-input-cap" /><Button onClick={() => void attach()}>关联设备</Button></Space><List size="small" dataSource={assets} renderItem={(row) => <List.Item>{row.asset_no}</List.Item>} locale={{ emptyText: '暂无关联设备' }} /></> },
        { key: 'timeline', label: '时间线', children: activities.length ? <Timeline items={activities.map((row) => ({ children: `${String(row.occurred_at ?? '')} · ${String(row.subject)}` }))} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无时间线" /> },
      ]} />}
    </Drawer>
  )
}

export function CrmLifecyclePage() {
  const { message } = App.useApp()
  const [items, setItems] = useState<CrmRecord[]>([])
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { const res = await listCrm('customers' as CrmResource, { page: 1, page_size: 100, include_pool: true } as never); setItems(res.items); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setItems([]) } }, [])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ error, count: items.length })
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">公海与去重</h2><p className="ops-page-subtitle">认领公海客户；重复组由后端按规范化名称计算。</p></div></header>{phase === 'error' ? <Alert type="error" showIcon message="公海取不到" description={error} /> : <div className="ops-card"><Table rowKey="id" size="small" dataSource={items} pagination={false} columns={[{ title: '名称', dataIndex: 'name' }, { title: '释放原因', dataIndex: 'pool_reason' }, { title: '操作', render: (_: unknown, row: CrmRecord) => <Button size="small" onClick={async () => { try { await claimFromPool('customers', row.id); message.success('已认领'); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>认领</Button> }]} locale={{ emptyText: '公海暂无客户' }} /></div>}</div></div>
}
