/**
 * UserManager.tsx — 用户管理页 (CRUD + 重置密码)
 * 对应后端 5 个端点: list/create/update/disable/reset-password
 */

import { useState, useEffect, useMemo } from 'react'
import { Button, Input, Select, Space, App as AntApp, Tooltip, Alert } from 'antd'
import { PlusOutlined, ReloadOutlined, StopOutlined, EditOutlined } from '@ant-design/icons'
import SemanticTag from './SemanticTag'
import {
  listUsers, createUser, updateUser, disableUser, resetPassword,
  listRoles, listTeams, type AdminUser, type AdminRole, type AdminTeam,
} from '../api/admin'
import { DataTable, FormDialog, FormGrid, PageToolbar, Pagination, Panel, SearchInput } from './ui'
import { fetchPhase } from './fetchState'

export default function UserManager() {
  const { message, modal } = AntApp.useApp()
  const [users, setUsers] = useState<AdminUser[]>([])
  const [roles, setRoles] = useState<AdminRole[]>([])
  const [teams, setTeams] = useState<AdminTeam[]>([])
  const [loading, setLoading] = useState(false)
  // ⭐ 批次 8-T: 列表取不到的原因必须**留在界面上** (toast 会自己消失)。
  const [loadError, setLoadError] = useState<string | null>(null)
  // ⭐⭐⭐ 批次 8-Z: 角色清单 / 团队清单是**独立的数据源** ——
  //   它们的失败**不许**拖垮用户列表 (以前是 Promise.all([users, roles, teams]))
  //   ⇒ 角色清单一挂, 用户清单虽然取到了却被整个丢弃 ⇒ 管理员以为系统里
  //   一个用户都没有(后端永远有 admin) ⇒ 还会去重建用户/重置密码。
  const [rolesError, setRolesError] = useState<string | null>(null)
  const [teamsError, setTeamsError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [searchDraft, setSearchDraft] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  // 创建用户 Modal
  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState({ username: '', roleIds: [] as string[], teamId: '' })
  const [creating, setCreating] = useState(false)

  // 编辑用户 Modal
  const [editUser, setEditUser] = useState<AdminUser | null>(null)
  const [editForm, setEditForm] = useState({ roleIds: [] as string[], teamId: '', status: 'active' })
  const [saving, setSaving] = useState(false)

  const loadAll = async () => {
    setLoading(true)
    setLoadError(null)
    setRolesError(null)
    setTeamsError(null)
    // ⭐⭐⭐ 8-Z: 三个端点**各自独立**结算 (allSettled), 不再绑成一个失败单元。
    const [usersRes, rolesRes, teamsRes] = await Promise.allSettled([
      listUsers(),
      listRoles(),
      listTeams(),
    ])
    if (usersRes.status === 'fulfilled') {
      setUsers(usersRes.value.users)
    } else {
      // ⭐ 批次 8-T: toast 会自己消失 ⇒ 表里必须**留下**失败原因。
      setLoadError(usersRes.reason?.message ?? '用户列表加载失败')
      message.error(usersRes.reason?.message ?? '用户列表加载失败')
    }
    if (rolesRes.status === 'fulfilled') {
      setRoles(rolesRes.value.roles)
    } else {
      // ⚠️ 失败原因**指向它自己**(角色清单), 不指向用户列表。
      setRolesError(rolesRes.reason?.message ?? '角色清单加载失败')
      message.error(rolesRes.reason?.message ?? '角色清单加载失败')
    }
    if (teamsRes.status === 'fulfilled') {
      setTeams(teamsRes.value.teams)
    } else {
      setTeamsError(teamsRes.reason?.message ?? '团队清单加载失败')
      message.error(teamsRes.reason?.message ?? '团队清单加载失败')
    }
    setLoading(false)
  }

  useEffect(() => { loadAll() }, [])

  const filteredUsers = useMemo(() => {
    const keyword = query.trim().toLowerCase()
    if (!keyword) return users
    return users.filter((u) => `${u.username} ${u.team_id ?? ''}`.toLowerCase().includes(keyword))
  }, [query, users])
  const visibleUsers = filteredUsers.slice((page - 1) * pageSize, page * pageSize)
  const userPhase = fetchPhase({ loading, error: loadError, count: users.length })

  const handleCreate = async () => {
    if (!createForm.username.trim()) { message.warning('请输入用户名'); return }
    setCreating(true)
    try {
      const res = await createUser(createForm.username.trim(), createForm.roleIds, createForm.teamId || undefined)
      modal.info({
        title: '用户创建成功',
        content: (
          <div>
            <p>用户名: {createForm.username}</p>
            <p>初始密码: <strong className="admin-user-initial-password">{res.initial_password}</strong></p>
            <p className="admin-user-hint">请将密码告知用户，此密码仅显示一次</p>
          </div>
        ),
      })
      setCreateOpen(false)
      setCreateForm({ username: '', roleIds: [], teamId: '' })
      loadAll()
    } catch (e: any) { message.error(e.message) }
    finally { setCreating(false) }
  }

  const handleEdit = (user: AdminUser) => {
    setEditUser(user)
    setEditForm({ roleIds: user.roles, teamId: user.team_id || '', status: user.status })
  }

  const handleSaveEdit = async () => {
    if (!editUser) return
    setSaving(true)
    try {
      await updateUser(editUser.id, {
        role_ids: editForm.roleIds,
        // ⚠️ 必须发 `null` 而不是 `undefined`:
        //   undefined 会被 JSON.stringify 整个丢掉 → 后端收不到 team_id →
        //   清空团队被静默吞掉 → 界面弹「已更新」而团队纹丝不动。
        //   null 会被原样发出, 后端据此判定"明确要清空"。
        team_id: editForm.teamId || null,
        status: editForm.status,
      })
      message.success('已更新')
      setEditUser(null)
      loadAll()
    } catch (e: any) { message.error(e.message) }
    finally { setSaving(false) }
  }

  const handleDisable = (user: AdminUser) => {
    modal.confirm({
      title: '禁用用户',
      content: `确定禁用「${user.username}」？禁用后该用户无法登录。`,
      okText: '禁用', okType: 'danger',
      onOk: async () => {
        try { await disableUser(user.id); message.success('已禁用'); loadAll() }
        catch (e: any) { message.error(e.message) }
      },
    })
  }

  const handleReset = (user: AdminUser) => {
    modal.confirm({
      title: '重置密码',
      content: `确定重置「${user.username}」的密码？`,
      okText: '重置',
      onOk: async () => {
        try {
          const res = await resetPassword(user.id)
          modal.info({
            title: '密码已重置',
            content: <p>新临时密码: <strong className="admin-user-initial-password">{res.initial_password}</strong></p>,
          })
        } catch (e: any) { message.error(e.message) }
      },
    })
  }

  const columns = [
    { title: '用户名', dataIndex: 'username', key: 'username' },
    {
      title: '角色', key: 'roles',
      render: (_: any, r: AdminUser) => (
        <Space size={4} wrap>
          {r.roles.map(rid => {
            const role = roles.find(rr => rr.id === rid || rr.name === rid)
            return <SemanticTag key={rid} tone={rid === 'role_admin' || rid === 'admin' ? 'var(--brand-text)' : 'var(--text-tertiary)'} variant="dot">{role?.name || rid}</SemanticTag>
          })}
        </Space>
      ),
    },
    {
      title: '团队', key: 'team',
      render: (_: any, r: AdminUser) => teams.find(t => t.id === r.team_id)?.name || r.team_id || '-',
    },
    {
      title: '状态', dataIndex: 'status', key: 'status',
      render: (s: string) => <SemanticTag tone={s === 'active' ? 'var(--success)' : 'var(--danger)'}>{s === 'active' ? '正常' : '已禁用'}</SemanticTag>,
    },
    {
      title: '操作', key: 'action', width: 160,
      render: (_: any, r: AdminUser) => (
        <Space size={4}>
          {/* ⚠️ aria-label 必填: Tooltip 的 title 只在悬停时进 DOM, 不是
              按钮的可访问名。少了它读屏器只会念"按钮", 浏览器测试也定位不到。 */}
          <Tooltip title="编辑"><Button type="text" size="small" aria-label={`编辑用户 ${r.username}`} icon={<EditOutlined />} onClick={() => handleEdit(r)} /></Tooltip>
          <Tooltip title="重置密码"><Button type="text" size="small" aria-label={`重置密码 ${r.username}`} icon={<ReloadOutlined />} onClick={() => handleReset(r)} /></Tooltip>
          <Tooltip title="禁用"><Button type="text" size="small" danger aria-label={`禁用用户 ${r.username}`} icon={<StopOutlined />} onClick={() => handleDisable(r)} disabled={r.status === 'disabled'} /></Tooltip>
        </Space>
      ),
    },
  ]

  return (
    <div className="usrm-box">
      <div className="admin-user-section-head">
        <h3 className="admin-user-title">用户管理</h3>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>创建用户</Button>
      </div>
      {/* ⭐⭐⭐ 8-Z: 角色/团队清单取不到 ⇒ **局部**说明 + 用户表照常显示。
          以前是「整张表取不到」⇒ 管理员以为系统里一个用户都没有。 */}
      {rolesError || teamsError ? (
        <div data-testid="user-admin-partial-error">
          <Alert
            type="warning"
            showIcon
            message="部分清单取不到"
            description={[
              rolesError ? `角色清单取不到: ${rolesError}` : null,
              teamsError ? `团队清单取不到: ${teamsError}` : null,
            ]
              .filter(Boolean)
              .join('；')}
          />
        </div>
      ) : null}
      <Panel>
      <PageToolbar
        filters={
          <SearchInput
            value={searchDraft}
            onChange={setSearchDraft}
            onSearch={(value) => { setQuery(value); setPage(1) }}
            placeholder="搜索用户名或团队"
          />
        }
        actions={<span>共 {filteredUsers.length} 条</span>}
      />
      <DataTable
        dataSource={visibleUsers}
        columns={columns}
        rowKey="id"
        loading={loading}
        error={userPhase === 'error' ? loadError : null}
        onRetry={() => void loadAll()}
        emptyText="还没有用户。"
      />
      <Pagination
        page={page}
        pageSize={pageSize}
        total={filteredUsers.length}
        onChange={(nextPage, nextSize) => { setPage(nextPage); setPageSize(nextSize) }}
      />
      </Panel>

      <FormDialog
        title="创建用户"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={handleCreate}
        busy={creating}
        confirmText="创建"
      >
        <div className="admin-user-form">
          <FormGrid>
          <div>
            <div className="admin-user-form-label">用户名</div>
            <Input value={createForm.username} onChange={e => setCreateForm({ ...createForm, username: e.target.value })} placeholder="输入用户名" autoFocus />
          </div>
          <div>
            <div className="admin-user-form-label">角色</div>
            <Select mode="multiple" className="fe-control-full" value={createForm.roleIds} onChange={v => setCreateForm({ ...createForm, roleIds: v })}
              data-testid="user-create-role"
              options={roles.map(r => ({ value: r.id, label: `${r.name}${r.is_system ? ' (系统)' : ''}` }))} placeholder="选择角色" />
          </div>
          <div>
            <div className="admin-user-form-label">团队</div>
            <Select className="fe-control-full" value={createForm.teamId || undefined} onChange={v => setCreateForm({ ...createForm, teamId: v || '' })}
              data-testid="user-create-team"
              options={teams.map(t => ({ value: t.id, label: t.name }))} placeholder="选择团队" allowClear />
          </div>
          </FormGrid>
        </div>
      </FormDialog>

      <FormDialog
        title={editUser ? `编辑用户 — ${editUser.username}` : ''}
        open={!!editUser}
        onCancel={() => setEditUser(null)}
        onOk={handleSaveEdit}
        busy={saving}
        confirmText="保存"
      >
        <div className="admin-user-form">
          <FormGrid>
          <div>
            <div className="admin-user-form-label">角色</div>
            <Select mode="multiple" className="fe-control-full" value={editForm.roleIds} onChange={v => setEditForm({ ...editForm, roleIds: v })}
              data-testid="user-edit-role"
              options={roles.map(r => ({ value: r.id, label: `${r.name}${r.is_system ? ' (系统)' : ''}` }))} />
          </div>
          <div>
            <div className="admin-user-form-label">团队</div>
            <Select className="fe-control-full" value={editForm.teamId || undefined} onChange={v => setEditForm({ ...editForm, teamId: v || '' })}
              data-testid="user-edit-team"
              options={teams.map(t => ({ value: t.id, label: t.name }))} allowClear />
          </div>
          <div>
            <div className="admin-user-form-label">状态</div>
            <Select className="fe-control-full" value={editForm.status} onChange={v => setEditForm({ ...editForm, status: v })}
              data-testid="user-edit-status"
              options={[{ value: 'active', label: '正常' }, { value: 'disabled', label: '已禁用' }]} />
          </div>
          </FormGrid>
        </div>
      </FormDialog>
    </div>
  )
}
