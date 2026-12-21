/** M08：报警管理与检修工单页面。 */

import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Form, Input, Modal, Select, Space, Table } from 'antd'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import { ackAlarm, closeWorkOrder, createWorkOrder, listAlarms, listWorkOrders } from '../../api/opsEquipment'
import type { AlarmRow, WorkOrderRow } from '../../api/operations'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'

export function AlarmsPage() {
  const { message } = App.useApp()
  const [rows, setRows] = useState<AlarmRow[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try { setRows((await listAlarms()).alarms) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setRows([]) }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ loading, error, count: rows.length })
  return <div className="ops-page"><div className="ops-page-inner">
    <header className="ops-page-head"><div><h2 className="ops-page-title">报警管理</h2><p className="ops-page-subtitle">确认操作经 ActionBus 并进入动作账本。</p></div><Button icon={<ReloadOutlined />} onClick={() => void load()}>刷新</Button></header>
    {phase === 'error' && <Alert type="error" showIcon message="报警取不到" description={error} />}
    <div className="ops-card"><Table<AlarmRow> rowKey="id" size="small" loading={loading} dataSource={rows} pagination={false} columns={[
      { title: '时间', dataIndex: 'alarm_time' }, { title: '设备键', dataIndex: 'device_key' }, { title: '报警码', dataIndex: 'alarm_code' }, { title: '等级', dataIndex: 'severity' }, { title: '状态', dataIndex: 'status' },
      { title: '操作', key: 'action', render: (_: unknown, row: AlarmRow) => row.status === 'active' ? <Button size="small" onClick={async () => { try { const out = await ackAlarm(row.id); message.success(out.status === 'EXECUTED' ? '已确认' : out.reason); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>确认</Button> : null },
    ]} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : loading ? '加载中…' : '暂无报警' }} /></div>
  </div></div>
}

export function WorkOrdersPage() {
  const { message } = App.useApp()
  const [rows, setRows] = useState<WorkOrderRow[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try { setRows((await listWorkOrders()).work_orders) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setRows([]) }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ loading, error, count: rows.length })
  const submit = async () => {
    const values = await form.validateFields()
    try { const out = await createWorkOrder(values); message.info(out.status === 'PENDING_APPROVAL' ? '已提交审批，审批通过后创建工单' : '工单已创建'); setOpen(false); await load() }
    catch (e) { message.error(e instanceof Error ? e.message : String(e)) }
  }
  return <div className="ops-page"><div className="ops-page-inner">
    <header className="ops-page-head"><div><h2 className="ops-page-title">检修工单</h2><p className="ops-page-subtitle">新建工单沿用 ActionBus 的外副作用审批规则。</p></div><Space><Button icon={<ReloadOutlined />} onClick={() => void load()}>刷新</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); setOpen(true) }}>新建工单</Button></Space></header>
    {phase === 'error' && <Alert type="error" showIcon message="工单取不到" description={error} />}
    <div className="ops-card"><Table<WorkOrderRow> rowKey="id" size="small" loading={loading} dataSource={rows} pagination={false} columns={[
      { title: 'ID', dataIndex: 'id' }, { title: '设备', dataIndex: 'asset_no' }, { title: '类型', dataIndex: 'type' }, { title: '优先级', dataIndex: 'priority' }, { title: '状态', dataIndex: 'status' }, { title: '说明', dataIndex: 'description' },
      { title: '操作', key: 'action', render: (_: unknown, row: WorkOrderRow) => row.closed_at ? null : <Button size="small" onClick={async () => { try { const out = await closeWorkOrder(row.id); message.success(out.status === 'EXECUTED' ? '已关闭' : out.reason); await load() } catch (e) { message.error(e instanceof Error ? e.message : String(e)) } }}>关闭</Button> },
    ]} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : loading ? '加载中…' : '暂无工单' }} /></div>
    <Modal open={open} title="新建检修工单" onOk={() => void submit()} onCancel={() => setOpen(false)} destroyOnHidden><Form form={form} layout="vertical">
      <Form.Item name="asset_no" label="设备台账编号" rules={[{ required: true }]}><Input placeholder="EQ-0001" /></Form.Item>
      <Form.Item name="type" label="工单类型" rules={[{ required: true }]}><Select options={['故障检修', '计划检修', '临时停机'].map((v) => ({ label: v, value: v }))} /></Form.Item>
      <Form.Item name="priority" label="优先级" initialValue="P2"><Select options={['P1', 'P2', 'P3'].map((v) => ({ label: v, value: v }))} /></Form.Item>
      <Form.Item name="description" label="说明"><Input.TextArea rows={3} /></Form.Item>
    </Form></Modal>
  </div></div>
}
