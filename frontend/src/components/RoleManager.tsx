/**
 * RoleManager.tsx — 角色管理页 (CRUD + 权限分配矩阵)
 */

import { useState, useEffect, useMemo } from 'react'
import { Button, Input, Checkbox, App as AntApp, Tooltip, Space, Divider, Alert, Select } from 'antd'
import { PlusOutlined, EditOutlined, DeleteOutlined } from '@ant-design/icons'
import { listRoles, createRole, updateRole, deleteRole, listPermissions, getRoleDataScopes, updateRoleDataScopes, type AdminRole, type AdminPermission, type RoleDataScope } from '../api/admin'
import { DataTable, FormDialog, FormGrid, FormGridWide, PageToolbar, Pagination, Panel, SearchInput, StatusTag } from './ui'
import { fetchPhase } from './fetchState'

const CheckboxGroup = Checkbox.Group

export default function RoleManager() {
  const { message, modal } = AntApp.useApp()
  const [roles, setRoles] = useState<AdminRole[]>([])
  const [permissions, setPermissions] = useState<AdminPermission[]>([])
  const [loading, setLoading] = useState(false)
  // ⭐ 批次 8-T: 列表取不到的原因必须**留在界面上** ——
  //   以前只有一个自动消失的 toast, 表里永远是 antd 的「暂无数据」,
  //   管理员会以为系统里一个角色都没有 (后端永远有 admin/editor/viewer)。
  const [loadError, setLoadError] = useState<string | null>(null)
  // ⭐⭐⭐ 批次 8-Z: 权限清单是**独立的数据源** —— 它的失败**不许**拖垮角色列表。
  //   以前这里是 `Promise.all([listRoles(), listPermissions()])` ⇒ 权限清单一挂,
  //   **角色清单虽然取到了却被整个丢弃** ⇒ 表里显示「取不到」+ 错误详情写着
  //   「权限清单端点 500」⇒ ① 管理员以为系统里一个角色都没有(后端永远有
  //   admin/editor/viewer) ⇒ ② 排查被引到 /admin/roles(其实它 200 了)。
  const [permissionsError, setPermissionsError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [searchDraft, setSearchDraft] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState({ name: '', description: '', permissionIds: [] as string[] })
  const [creating, setCreating] = useState(false)

  const [editRole, setEditRole] = useState<AdminRole | null>(null)
  const [editForm, setEditForm] = useState({ name: '', description: '', permissionIds: [] as string[] })
  const [saving, setSaving] = useState(false)
  const [scopeRole, setScopeRole] = useState<AdminRole | null>(null)
  const [scopeValues, setScopeValues] = useState<Record<string, 'ALL' | 'TEAM' | 'SELF'>>({})
  const [scopeSaving, setScopeSaving] = useState(false)

  const scopeResources = ['crm.customer', 'crm.lead', 'crm.contact', 'crm.activity', 'crm.opportunity', 'crm.task', 'crm.quote', 'crm.contract', 'crm.payment', 'ops.ticket', 'ops.delivery', 'ops.success']

  const openScopes = async (role: AdminRole) => {
    setScopeRole(role)
    try {
      const result = await getRoleDataScopes(role.id)
      const values: Record<string, 'ALL' | 'TEAM' | 'SELF'> = {}
      for (const item of result.scopes) values[`${item.resource}:${item.action}`] = item.scope_type
      setScopeValues(values)
    } catch (e: unknown) {
      message.error(e instanceof Error ? e.message : String(e))
      setScopeValues({})
    }
  }

  const saveScopes = async () => {
    if (!scopeRole) return
    setScopeSaving(true)
    const scopes: RoleDataScope[] = Object.entries(scopeValues).map(([key, scope_type]) => {
      const [resource, action] = key.split(':')
      return { resource, action: action as 'read' | 'write', scope_type }
    })
    try {
      await updateRoleDataScopes(scopeRole.id, scopes)
      message.success('数据范围已保存')
      setScopeRole(null)
    } catch (e: unknown) {
      message.error(e instanceof Error ? e.message : String(e))
    } finally {
      setScopeSaving(false)
    }
  }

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
    setLoadError(null)
    setPermissionsError(null)
    // ⭐⭐⭐ 8-Z: 两个端点**各自独立**结算 (allSettled), 不再绑成一个失败单元。
    //   allSettled 不 reject ⇒ 一个挂了, 另一个的结果照样拿得到。
    const [rolesRes, permsRes] = await Promise.allSettled([listRoles(), listPermissions()])
    if (rolesRes.status === 'fulfilled') {
      setRoles(rolesRes.value.roles)
    } else {
      // ⭐ 批次 8-T: toast 会自己消失 ⇒ 表里必须**留下**失败原因。
      setLoadError(rolesRes.reason?.message ?? '角色列表加载失败')
      message.error(rolesRes.reason?.message ?? '角色列表加载失败')
    }
    if (permsRes.status === 'fulfilled') {
      setPermissions(permsRes.value.permissions)
    } else {
      // ⚠️ 失败原因**指向它自己**(权限清单), 不指向角色列表。
      setPermissionsError(permsRes.reason?.message ?? '权限清单加载失败')
      message.error(permsRes.reason?.message ?? '权限清单加载失败')
    }
    setLoading(false)
  }
  useEffect(() => { load() }, [])

  const filteredRoles = useMemo(() => {
    const keyword = query.trim().toLowerCase()
    if (!keyword) return roles
    return roles.filter((role) => `${role.name} ${role.description ?? ''}`.toLowerCase().includes(keyword))
  }, [query, roles])
  const visibleRoles = filteredRoles.slice((page - 1) * pageSize, page * pageSize)
  const rolePhase = fetchPhase({ loading, error: loadError, count: roles.length })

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
      // ⭐ 8-M: 系统角色的权限由代码定义 (后端 app/rbac.py), 不可编辑。
      //   这里**不发** permission_ids —— 界面只读还不够, 后端也会拒 (409),
      //   两层都在, 才不会出现"前端藏了按钮、直调接口照样能改"的假只读。
      else { delete data.permission_ids }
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
    { title: '角色名', dataIndex: 'name', key: 'name', render: (name: string, r: AdminRole) => <Space>{name}{r.is_system && <StatusTag tone="primary">系统</StatusTag>}</Space> },
    { title: '描述', dataIndex: 'description', key: 'description' },
    { title: '权限数', key: 'permCount', render: (_: any, r: AdminRole) => r.permissions.length },
    {
      title: '操作', key: 'action', width: 240,
      render: (_: any, r: AdminRole) => (
        <Space size={4}>
          <Button type="link" size="small" href={`/admin/roles/${encodeURIComponent(r.id)}`}>详情</Button>
          {/* ⚠️ aria-label 必填: Tooltip 的 title 只在悬停时进 DOM, 不是
              按钮的可访问名。少了它读屏器只会念"按钮", 浏览器测试也定位不到。 */}
          <Tooltip title="编辑"><Button type="text" size="small" aria-label={`编辑角色 ${r.name}`} icon={<EditOutlined />} onClick={() => handleEdit(r)} /></Tooltip>
          <Button type="text" size="small" onClick={() => void openScopes(r)}>数据范围</Button>
          <Tooltip title="删除"><Button type="text" size="small" danger aria-label={`删除角色 ${r.name}`} icon={<DeleteOutlined />} onClick={() => handleDelete(r)} disabled={r.is_system} /></Tooltip>
        </Space>
      ),
    },
  ]

  // 权限分配矩阵渲染 (按 category 分组)
  // ⚠️ disabled=true 时**不可勾选** —— 系统角色的权限由代码定义,
  //   界面上必须如实表现为只读, 不能让人以为"勾了就能改"。
  const renderPermissionMatrix = (
    selected: string[],
    onChange: (ids: string[]) => void,
    disabled = false,
  ) => (
    <div data-testid="role-perm-matrix" data-readonly={disabled || permissionsError !== null ? 'true' : 'false'}>
      {/* ⭐⭐⭐ 8-Z: 权限清单取不到 ⇒ 这里必须**说出来**,
          而且**不许**渲染成一个空的勾选组 (那会让人以为"这个类别没有权限")
          ⇒ 明说 + 整个矩阵禁用 (界面不许许诺做不到的事)。 */}
      {permissionsError ? (
        <div data-testid="role-perm-matrix-error">
          <Alert type="error" showIcon message="权限清单取不到" description={permissionsError} />
        </div>
      ) : (
        Object.entries(permissionGroups).map(([cat, perms]) => (
        <div key={cat} className="admin-role-permission-group">
          <div className="admin-role-permission-group-title">{cat}</div>
          <CheckboxGroup value={selected} onChange={onChange} disabled={disabled || permissionsError !== null}>
            <Space direction="vertical" size={4}>
              {perms.map(p => (
                <Checkbox key={p.id} value={p.id}>
                  <span className="admin-role-permission-code">{p.code}</span>
                  <span className="admin-role-permission-desc">{p.description}</span>
                </Checkbox>
              ))}
            </Space>
          </CheckboxGroup>
        </div>
      ))
      )}
    </div>
  )

  return (
    <div className="role-box-p">
      <div className="admin-role-section-head">
        <h3 className="admin-role-title">角色权限管理</h3>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>创建角色</Button>
      </div>
      <Panel>
      <PageToolbar
        filters={
          <SearchInput
            value={searchDraft}
            onChange={setSearchDraft}
            onSearch={(value) => { setQuery(value); setPage(1) }}
            placeholder="搜索角色名或描述"
          />
        }
        actions={<span>共 {filteredRoles.length} 条</span>}
      />
      <DataTable
        dataSource={visibleRoles}
        columns={columns}
        rowKey="id"
        loading={loading}
        error={rolePhase === 'error' ? loadError : null}
        emptyText="还没有角色。"
        onRetry={() => void load()}
      />
      <Pagination
        page={page}
        pageSize={pageSize}
        total={filteredRoles.length}
        onChange={(nextPage, nextSize) => { setPage(nextPage); setPageSize(nextSize) }}
      />
      </Panel>

      {/* 创建角色 Modal */}
      <FormDialog title="创建角色" open={createOpen} onCancel={() => setCreateOpen(false)} onOk={handleCreate} busy={creating} confirmText="创建">
        <div className="admin-role-form">
          <FormGrid>
            <div><div className="admin-role-form-label">角色名</div><Input value={createForm.name} onChange={e => setCreateForm({ ...createForm, name: e.target.value })} autoFocus /></div>
            <div><div className="admin-role-form-label">描述</div><Input value={createForm.description} onChange={e => setCreateForm({ ...createForm, description: e.target.value })} /></div>
          </FormGrid>
          <Divider className="fe-divider-tight" />
          {renderPermissionMatrix(createForm.permissionIds, ids => setCreateForm({ ...createForm, permissionIds: ids }))}
        </div>
      </FormDialog>

      <FormDialog title={scopeRole ? `数据范围 — ${scopeRole.name}` : ''} open={!!scopeRole} onCancel={() => setScopeRole(null)} onOk={() => saveScopes()} busy={scopeSaving} confirmText="保存" width={640}>
        <Alert type="info" showIcon message="读写范围可分别配置为全部 / 本团队 / 本人；admin 角色始终拥有全部范围。" />
        <FormGrid>
        {scopeResources.map((resource) => (
          <FormGridWide key={resource}>
          <div className="admin-role-form">
            <div className="admin-role-form-label">{resource}</div>
            <Space>
              <span>读</span>
              <Select className="fe-select-cap" placeholder="默认" value={scopeValues[`${resource}:read`]} onChange={(value) => setScopeValues((old) => ({ ...old, [`${resource}:read`]: value }))} options={['ALL', 'TEAM', 'SELF'].map((value) => ({ label: value, value }))} />
              <span>写</span>
              <Select className="fe-select-cap" placeholder="默认" value={scopeValues[`${resource}:write`]} onChange={(value) => setScopeValues((old) => ({ ...old, [`${resource}:write`]: value }))} options={['ALL', 'TEAM', 'SELF'].map((value) => ({ label: value, value }))} />
            </Space>
          </div>
          </FormGridWide>
        ))}
        </FormGrid>
      </FormDialog>

      <FormDialog title={editRole ? `编辑角色 — ${editRole.name}` : ''} open={!!editRole} onCancel={() => setEditRole(null)} onOk={handleSaveEdit} busy={saving} confirmText="保存">
        <div className="admin-role-form">
          <FormGrid>
          <div>
            <div className="admin-role-form-label">角色名</div>
            <Input value={editForm.name} onChange={e => setEditForm({ ...editForm, name: e.target.value })} disabled={editRole?.is_system} />
            {editRole?.is_system && <span className="admin-role-system-hint">系统角色不可改名</span>}
          </div>
          <div><div className="admin-role-form-label">描述</div><Input value={editForm.description} onChange={e => setEditForm({ ...editForm, description: e.target.value })} disabled={editRole?.is_system} /></div>
          </FormGrid>
          <Divider className="fe-divider-tight" />
          {renderPermissionMatrix(
            editForm.permissionIds,
            ids => setEditForm({ ...editForm, permissionIds: ids }),
            // ⭐ 系统角色只读
            editRole?.is_system === true,
          )}
          {editRole?.is_system && (
            <div className="admin-role-system-hint" data-testid="role-perm-readonly-note">
              系统角色的权限由代码定义 (不可修改)
            </div>
          )}
        </div>
      </FormDialog>
    </div>
  )
}
