/**
 * TeamManager.tsx — 团队管理页 (CRUD)
 */

import { useState, useEffect } from 'react'
import { Table, Button, Modal, Input, App as AntApp, Tooltip, Space } from 'antd'
import { PlusOutlined, EditOutlined, DeleteOutlined } from '@ant-design/icons'
import { listTeams, createTeam, updateTeam, deleteTeam, type AdminTeam } from '../api/admin'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'

export default function TeamManager() {
  const { message, modal } = AntApp.useApp()
  const [teams, setTeams] = useState<AdminTeam[]>([])
  const [loading, setLoading] = useState(false)
  // ⭐ 批次 8-T: 列表取不到的原因必须**留在界面上** (toast 会自己消失)。
  const [loadError, setLoadError] = useState<string | null>(null)

  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState({ name: '', description: '' })
  const [creating, setCreating] = useState(false)

  const [editTeam, setEditTeam] = useState<AdminTeam | null>(null)
  const [editForm, setEditForm] = useState({ name: '', description: '' })
  const [saving, setSaving] = useState(false)

  const load = async () => {
    setLoading(true)
    setLoadError(null)
    try { const res = await listTeams(); setTeams(res.teams) }
    catch (e: any) {
      // ⭐ 批次 8-T: toast 会自己消失 ⇒ 表里必须**留下**失败原因。
      setLoadError(e?.message ?? '团队列表加载失败')
      message.error(e.message)
    }
    finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  // ⭐ 批次 8-T: 「没有团队」与「团队取不到」是两件事。
  const teamPhase = fetchPhase({ loading, error: loadError, count: teams.length })

  const handleCreate = async () => {
    if (!createForm.name.trim()) { message.warning('请输入团队名'); return }
    setCreating(true)
    try { await createTeam(createForm.name.trim(), createForm.description); message.success('已创建'); setCreateOpen(false); setCreateForm({ name: '', description: '' }); load() }
    catch (e: any) { message.error(e.message) }
    finally { setCreating(false) }
  }

  const handleEdit = (team: AdminTeam) => { setEditTeam(team); setEditForm({ name: team.name, description: team.description }) }
  const handleSaveEdit = async () => {
    if (!editTeam) return
    setSaving(true)
    try { await updateTeam(editTeam.id, { name: editForm.name, description: editForm.description }); message.success('已更新'); setEditTeam(null); load() }
    catch (e: any) { message.error(e.message) }
    finally { setSaving(false) }
  }

  const handleDelete = (team: AdminTeam) => {
    modal.confirm({
      title: '删除团队', content: `确定删除「${team.name}」？团队下有成员时无法删除。`, okText: '删除', okType: 'danger',
      onOk: async () => { try { await deleteTeam(team.id); message.success('已删除'); load() } catch (e: any) { message.error(e.message) } },
    })
  }

  const columns = [
    { title: '团队名', dataIndex: 'name', key: 'name' },
    { title: '描述', dataIndex: 'description', key: 'description' },
    {
      title: '操作', key: 'action', width: 120,
      render: (_: any, r: AdminTeam) => (
        <Space size={4}>
          {/* ⚠️ aria-label 必填: Tooltip 的 title 只在悬停时进 DOM, 不是
              按钮的可访问名。少了它读屏器只会念"按钮", 浏览器测试也定位不到。 */}
          <Tooltip title="编辑"><Button type="text" size="small" aria-label={`编辑团队 ${r.name}`} icon={<EditOutlined />} onClick={() => handleEdit(r)} /></Tooltip>
          <Tooltip title="删除"><Button type="text" size="small" danger aria-label={`删除团队 ${r.name}`} icon={<DeleteOutlined />} onClick={() => handleDelete(r)} /></Tooltip>
        </Space>
      ),
    },
  ]

  return (
    <div className="team-box team-box--p-space-6">
      <div className="team-block team-block--mb-16-d-flex-jc-between-ai-center">
        <h3 className="team-box-m team-box-m--m-0">团队管理</h3>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>创建团队</Button>
      </div>
      <Table
        dataSource={teams}
        columns={columns}
        rowKey="id"
        loading={loading}
        size="small"
        pagination={{ pageSize: 20 }}
        // ⭐⭐ 批次 8-T: **必须显式声明 emptyText** ——
        //   不声明就落回 antd 默认的「暂无数据」, 于是"取不到"与"真的没有团队"同形。
        locale={{
          emptyText: (
            <FetchNotice
              phase={teamPhase}
              error={loadError}
              emptyText="还没有团队。"
              onRetry={() => void load()}
            />
          ),
        }}
      />

      <Modal title="创建团队" open={createOpen} onCancel={() => setCreateOpen(false)} onOk={handleCreate} confirmLoading={creating} okText="创建">
        <div className="team-col team-col--d-flex-fd-col-g-16">
          <div><div className="team-box-mb team-box-mb--mb-6-c-secondary-fs-base">团队名</div><Input value={createForm.name} onChange={e => setCreateForm({ ...createForm, name: e.target.value })} autoFocus /></div>
          <div><div className="team-box-mb team-box-mb--mb-6-c-secondary-fs-base">描述</div><Input.TextArea value={createForm.description} onChange={e => setCreateForm({ ...createForm, description: e.target.value })} rows={2} /></div>
        </div>
      </Modal>

      <Modal title={editTeam ? `编辑团队 — ${editTeam.name}` : ''} open={!!editTeam} onCancel={() => setEditTeam(null)} onOk={handleSaveEdit} confirmLoading={saving} okText="保存">
        <div className="team-col team-col--d-flex-fd-col-g-16">
          <div><div className="team-box-mb team-box-mb--mb-6-c-secondary-fs-base">团队名</div><Input value={editForm.name} onChange={e => setEditForm({ ...editForm, name: e.target.value })} /></div>
          <div><div className="team-box-mb team-box-mb--mb-6-c-secondary-fs-base">描述</div><Input.TextArea value={editForm.description} onChange={e => setEditForm({ ...editForm, description: e.target.value })} rows={2} /></div>
        </div>
      </Modal>
    </div>
  )
}
