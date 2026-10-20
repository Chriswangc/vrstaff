/**
 * RoleManager.tsx — 角色管理页 (CRUD + 权限分配矩阵)
 */

import { useState, useEffect, useMemo } from 'react'
import { Table, Button, Modal, Input, Checkbox, App as AntApp, Tooltip, Space, Divider } from 'antd'
import { PlusOutlined, EditOutlined, DeleteOutlined } from '@ant-design/icons'
import SemanticTag from './SemanticTag'
import { listRoles, createRole, updateRole, deleteRole, listPermissions, type AdminRole, type AdminPermission } from '../api/admin'

const CheckboxGroup = Checkbox.Group

export default function RoleManager() {
  const { message, modal } = AntApp.useApp()
  const [roles, setRoles] = useState<AdminRole[]>([])
  const [permissions, setPermissions] = useState<AdminPermission[]>([])
  const [loading, setLoading] = useState(false)

  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState({ name: '', description: '', permissionIds: [] as string[] })
  const [creating, setCreating] = useState(false)

  const [editRole, setEditRole] = useState<AdminRole | null>(null)
  const [editForm, setEditForm] = useState({ name: '', description: '', permissionIds: [] as string[] })
  const [saving, setSaving] = useState(false)

  // 按 category 分组权限
  const permissionGroups = useMemo(() => {
    const groups: Record<string, AdminPermission[]> = {}
    for (const p of permissions) {
      if (!groups[p.category]) groups[p.category] = []
      groups[p.category].push(p)
    }
    return groups
  }, [permissions])

  const load = async () => {
    setLoading(true)
    try {
      const [r, p] = await Promise.all([listRoles(), listPermissions()])
      setRoles(r.roles); setPermissions(p.permissions)
    } catch (e: any) { message.error(e.message) }
    finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  const handleCreate = async () => {
    if (!createForm.name.trim()) { message.warning('请输入角色名'); return }
    setCreating(true)
    try { await createRole(createForm.name.trim(), createForm.description, createForm.permissionIds); message.success('已创建'); setCreateOpen(false); setCreateForm({ name: '', description: '', permissionIds: [] }); load() }
    catch (e: any) { message.error(e.message) }
    finally { setCreating(false) }
  }

  const handleEdit = (role: AdminRole) => {
    setEditRole(role)
    // 把 permission code 列表 → permission id 列表
    const permIds = permissions.filter(p => role.permissions.includes(p.code)).map(p => p.id)
    setEditForm({ name: role.name, description: role.description, permissionIds: permIds })
  }

  const handleSaveEdit = async () => {
    if (!editRole) return
    setSaving(true)
    try {
      const data: any = { permission_ids: editForm.permissionIds }
      if (!editRole.is_system) { data.name = editForm.name; data.description = editForm.description }
      await updateRole(editRole.id, data); message.success('已更新'); setEditRole(null); load()
    } catch (e: any) { message.error(e.message) }
    finally { setSaving(false) }
  }

  const handleDelete = (role: AdminRole) => {
    modal.confirm({
      title: '删除角色', content: `确定删除「${role.name}」？系统角色无法删除。`, okText: '删除', okType: 'danger',
      onOk: async () => { try { await deleteRole(role.id); message.success('已删除'); load() } catch (e: any) { message.error(e.message) } },
    })
  }

  const columns = [
    { title: '角色名', dataIndex: 'name', key: 'name', render: (name: string, r: AdminRole) => <Space>{name}{r.is_system && <SemanticTag tone="var(--brand-text)">系统</SemanticTag>}</Space> },
    { title: '描述', dataIndex: 'description', key: 'description' },
    { title: '权限数', key: 'permCount', render: (_: any, r: AdminRole) => r.permissions.length },
    {
      title: '操作', key: 'action', width: 120,
      render: (_: any, r: AdminRole) => (
        <Space size={4}>
          {/* ⚠️ aria-label 必填: Tooltip 的 title 只在悬停时进 DOM, 不是
              按钮的可访问名。少了它读屏器只会念"按钮", 浏览器测试也定位不到。 */}
          <Tooltip title="编辑"><Button type="text" size="small" aria-label={`编辑角色 ${r.name}`} icon={<EditOutlined />} onClick={() => handleEdit(r)} /></Tooltip>
          <Tooltip title="删除"><Button type="text" size="small" danger aria-label={`删除角色 ${r.name}`} icon={<DeleteOutlined />} onClick={() => handleDelete(r)} disabled={r.is_system} /></Tooltip>
        </Space>
      ),
    },
  ]

  // 权限分配矩阵渲染 (按 category 分组)
  const renderPermissionMatrix = (selected: string[], onChange: (ids: string[]) => void) => (
    <div>
      {Object.entries(permissionGroups).map(([cat, perms]) => (
        <div key={cat} style={{ marginBottom: 16 }}>
          <div style={{ marginBottom: 8, fontWeight: 600, fontSize: 'var(--text-base)', color: 'var(--text-secondary)' }}>{cat}</div>
          <CheckboxGroup value={selected} onChange={onChange}>
            <Space direction="vertical" size={4}>
              {perms.map(p => (
                <Checkbox key={p.id} value={p.id}>
                  <span style={{ fontSize: 'var(--text-base)' }}>{p.code}</span>
                  <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', marginLeft: 8 }}>{p.description}</span>
                </Checkbox>
              ))}
            </Space>
          </CheckboxGroup>
        </div>
      ))}
    </div>
  )

  return (
    <div style={{ padding: 'var(--space-6)' }}>
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 style={{ margin: 0 }}>角色权限管理</h3>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>创建角色</Button>
      </div>
      <Table dataSource={roles} columns={columns} rowKey="id" loading={loading} size="small" pagination={{ pageSize: 20 }} />

      {/* 创建角色 Modal */}
      <Modal title="创建角色" open={createOpen} onCancel={() => setCreateOpen(false)} onOk={handleCreate} confirmLoading={creating} okText="创建" width={600}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div><div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)' }}>角色名</div><Input value={createForm.name} onChange={e => setCreateForm({ ...createForm, name: e.target.value })} autoFocus /></div>
          <div><div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)' }}>描述</div><Input value={createForm.description} onChange={e => setCreateForm({ ...createForm, description: e.target.value })} /></div>
          <Divider style={{ margin: '4px 0' }} />
          {renderPermissionMatrix(createForm.permissionIds, ids => setCreateForm({ ...createForm, permissionIds: ids }))}
        </div>
      </Modal>

      {/* 编辑角色 Modal */}
      <Modal title={editRole ? `编辑角色 — ${editRole.name}` : ''} open={!!editRole} onCancel={() => setEditRole(null)} onOk={handleSaveEdit} confirmLoading={saving} okText="保存" width={600}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div>
            <div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)' }}>角色名</div>
            <Input value={editForm.name} onChange={e => setEditForm({ ...editForm, name: e.target.value })} disabled={editRole?.is_system} />
            {editRole?.is_system && <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)' }}>系统角色不可改名</span>}
          </div>
          <div><div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)' }}>描述</div><Input value={editForm.description} onChange={e => setEditForm({ ...editForm, description: e.target.value })} disabled={editRole?.is_system} /></div>
          <Divider style={{ margin: '4px 0' }} />
          {renderPermissionMatrix(editForm.permissionIds, ids => setEditForm({ ...editForm, permissionIds: ids }))}
        </div>
      </Modal>
    </div>
  )
}
