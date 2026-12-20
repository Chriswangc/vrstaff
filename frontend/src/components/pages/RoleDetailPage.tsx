/** 角色整页详情：权限矩阵、数据范围、成员与审计。 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Alert, App as AntApp, Button, Checkbox, Select, Space, Tabs } from 'antd'
import { ArrowLeftOutlined, ReloadOutlined } from '@ant-design/icons'
import { useNavigate, useParams } from 'react-router-dom'
import {
  getRoleDataScopes,
  listPermissions,
  listRoles,
  listTeams,
  listUsers,
  updateRole,
  updateRoleDataScopes,
  type AdminPermission,
  type AdminRole,
  type AdminTeam,
  type AdminUser,
  type RoleDataScope,
} from '../../api/admin'
import { listAuditLogs, type AuditLogRow } from '../../api/intelligence'
import { AppPageHeader, DataTable, PageContainer, Panel, StatusTag } from '../ui'
import { viewPath } from '../../views'
import { fetchPhase } from '../fetchState'

const CheckboxGroup = Checkbox.Group
const SCOPE_RESOURCES = [
  'crm.customer', 'crm.lead', 'crm.contact', 'crm.activity', 'crm.opportunity', 'crm.task',
  'crm.quote', 'crm.contract', 'crm.payment', 'ops.ticket', 'ops.delivery', 'ops.success',
]

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

export default function RoleDetailPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const { message } = AntApp.useApp()
  const [role, setRole] = useState<AdminRole | null>(null)
  const [permissions, setPermissions] = useState<AdminPermission[]>([])
  const [users, setUsers] = useState<AdminUser[]>([])
  const [teams, setTeams] = useState<AdminTeam[]>([])
  const [auditRows, setAuditRows] = useState<AuditLogRow[]>([])
  const [selectedPermissions, setSelectedPermissions] = useState<string[]>([])
  const [scopeValues, setScopeValues] = useState<Record<string, 'ALL' | 'TEAM' | 'SELF'>>({})
  const [loading, setLoading] = useState(true)
  const [savingPermissions, setSavingPermissions] = useState(false)
  const [savingScopes, setSavingScopes] = useState(false)
  const [roleError, setRoleError] = useState<string | null>(null)
  const [permissionsError, setPermissionsError] = useState<string | null>(null)
  const [usersError, setUsersError] = useState<string | null>(null)
  const [auditError, setAuditError] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!id) return
    setLoading(true)
    setRoleError(null)
    setPermissionsError(null)
    setUsersError(null)
    setAuditError(null)
    const [rolesRes, permissionsRes, usersRes, teamsRes, scopesRes, auditRes] = await Promise.allSettled([
      listRoles(), listPermissions(), listUsers(), listTeams(), getRoleDataScopes(id),
      listAuditLogs({ keyword: id }),
    ])
    if (rolesRes.status === 'fulfilled') {
      const found = rolesRes.value.roles.find((item) => item.id === id) ?? null
      setRole(found)
      if (!found) setRoleError(`角色 ${id} 不存在`)
      else setSelectedPermissions(permissionsRes.status === 'fulfilled'
        ? permissionsRes.value.permissions.filter((p) => found.permissions.includes(p.code)).map((p) => p.id)
        : [])
    } else {
      setRole(null)
      setRoleError(messageOf(rolesRes.reason, '角色详情取不到'))
    }
    if (permissionsRes.status === 'fulfilled') setPermissions(permissionsRes.value.permissions)
    else setPermissionsError(messageOf(permissionsRes.reason, '权限清单取不到'))
    if (usersRes.status === 'fulfilled') setUsers(usersRes.value.users)
    else setUsersError(messageOf(usersRes.reason, '成员清单取不到'))
    if (teamsRes.status === 'fulfilled') setTeams(teamsRes.value.teams)
    if (scopesRes.status === 'fulfilled') {
      const values: Record<string, 'ALL' | 'TEAM' | 'SELF'> = {}
      for (const item of scopesRes.value.scopes) values[`${item.resource}:${item.action}`] = item.scope_type
      setScopeValues(values)
    }
    if (auditRes.status === 'fulfilled') setAuditRows(auditRes.value.items)
    else setAuditError(messageOf(auditRes.reason, '角色审计取不到'))
    setLoading(false)
  }, [id])

  useEffect(() => { void load() }, [load])

  const permissionGroups = useMemo(() => {
    const groups: Record<string, AdminPermission[]> = {}
    for (const permission of permissions) {
      if (!groups[permission.category]) groups[permission.category] = []
      groups[permission.category].push(permission)
    }
    return groups
  }, [permissions])

  const members = useMemo(() => users.filter((user) =>
    role ? user.roles.includes(role.id) || user.roles.includes(role.name) : false), [role, users])
  const teamNames = useMemo(() => Object.fromEntries(teams.map((team) => [team.id, team.name])), [teams])
  const isSystem = role?.is_system === true
  const membersPhase = fetchPhase({ loading, error: usersError, count: members.length })
  const auditPhase = fetchPhase({ loading, error: auditError, count: auditRows.length })

  const savePermissions = async () => {
    if (!role || isSystem) return
    setSavingPermissions(true)
    try {
      await updateRole(role.id, { permission_ids: selectedPermissions })
      message.success('权限已保存')
      await load()
    } catch (error) {
      message.error(messageOf(error, '权限保存失败'))
    } finally {
      setSavingPermissions(false)
    }
  }

  const saveScopes = async () => {
    if (!role) return
    setSavingScopes(true)
    const scopes: RoleDataScope[] = Object.entries(scopeValues).map(([key, scope_type]) => {
      const [resource, action] = key.split(':')
      return { resource, action: action as 'read' | 'write', scope_type }
    })
    try {
      await updateRoleDataScopes(role.id, scopes)
      message.success('数据范围已保存')
      await load()
    } catch (error) {
      message.error(messageOf(error, '数据范围保存失败'))
    } finally {
      setSavingScopes(false)
    }
  }

  return (
    <PageContainer>
      <AppPageHeader
        title={role ? `角色 · ${role.name}` : '角色详情'}
        description={role?.description || `角色 ${id}`}
        actions={
          <Space>
            <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(viewPath('admin'))}>返回角色列表</Button>
            <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>刷新</Button>
          </Space>
        }
      />
      {roleError ? <Alert type="error" showIcon message="角色详情取不到" description={roleError} /> : null}
      {role ? (
        <Panel>
          <Tabs
            items={[
              {
                key: 'permissions',
                label: '权限矩阵',
                children: (
                  <div data-testid="role-detail-permissions">
                    {permissionsError ? <Alert type="error" showIcon message="权限清单取不到" description={permissionsError} /> : null}
                    {isSystem ? <Alert type="info" showIcon message="系统角色的权限由代码定义，不可修改。" /> : null}
                    <Space direction="vertical" size="middle">
                    {!permissionsError && !isSystem ? (
                      <Button type="primary" loading={savingPermissions} onClick={() => void savePermissions()}>
                        保存权限
                      </Button>
                    ) : null}
                    {!permissionsError ? Object.entries(permissionGroups).map(([category, items]) => (
                      <div key={category} className="admin-role-permission-group">
                        <div className="admin-role-permission-group-title">{category}</div>
                        <CheckboxGroup value={selectedPermissions} onChange={(ids) => setSelectedPermissions(ids as string[])} disabled={isSystem}>
                          <Space direction="vertical" size={4}>
                            {items.map((permission) => (
                              <Checkbox key={permission.id} value={permission.id}>
                                <span className="admin-role-permission-code">{permission.code}</span>
                                <span className="admin-role-permission-desc">{permission.description}</span>
                              </Checkbox>
                            ))}
                          </Space>
                        </CheckboxGroup>
                      </div>
                    )) : null}
                    </Space>
                  </div>
                ),
              },
              {
                key: 'scopes',
                label: '数据范围',
                children: (
                  <div data-testid="role-detail-scopes">
                    <Alert type="info" showIcon message="读写范围可分别配置为全部 / 本团队 / 本人；admin 角色始终拥有全部范围。" />
                    <Space direction="vertical" size="middle">
                    <Button type="primary" loading={savingScopes} disabled={role.name === 'admin'} onClick={() => void saveScopes()}>
                      保存数据范围
                    </Button>
                    {SCOPE_RESOURCES.map((resource) => (
                      <div key={resource} className="admin-role-form">
                        <div className="admin-role-form-label">{resource}</div>
                        <Space>
                          <span>读</span>
                          <Select className="fe-select-cap" placeholder="默认" value={scopeValues[`${resource}:read`]} onChange={(value) => setScopeValues((old) => ({ ...old, [`${resource}:read`]: value }))} options={['ALL', 'TEAM', 'SELF'].map((value) => ({ label: value, value }))} />
                          <span>写</span>
                          <Select className="fe-select-cap" placeholder="默认" value={scopeValues[`${resource}:write`]} onChange={(value) => setScopeValues((old) => ({ ...old, [`${resource}:write`]: value }))} options={['ALL', 'TEAM', 'SELF'].map((value) => ({ label: value, value }))} />
                        </Space>
                      </div>
                    ))}
                    </Space>
                  </div>
                ),
              },
              {
                key: 'members',
                label: `成员 (${members.length})`,
                children: (
                  <DataTable<AdminUser>
                    rowKey="id"
                    dataSource={members}
                    loading={loading}
                    error={membersPhase === 'error' ? usersError : null}
                    onRetry={() => void load()}
                    emptyText="这个角色还没有成员。"
                    columns={[
                      { title: '用户名', dataIndex: 'username' },
                      { title: '团队', render: (_: unknown, row: AdminUser) => (row.team_id ? teamNames[row.team_id] || row.team_id : '—') },
                      { title: '状态', dataIndex: 'status', render: (value: string) => <StatusTag tone={value === 'active' ? 'success' : 'default'}>{value === 'active' ? '正常' : '已禁用'}</StatusTag> },
                    ]}
                  />
                ),
              },
              {
                key: 'audit',
                label: '审计',
                children: (
                  <DataTable<AuditLogRow>
                    rowKey="id"
                    dataSource={auditRows}
                    loading={loading}
                    error={auditPhase === 'error' ? auditError : null}
                    onRetry={() => void load()}
                    emptyText="这个角色还没有审计记录。"
                    columns={[
                      { title: '时间', dataIndex: 'created_at', width: 180 },
                      { title: '操作者', dataIndex: 'actor_user_id', width: 140 },
                      { title: '动作', dataIndex: 'action', width: 180 },
                      { title: '结果', dataIndex: 'result', width: 100, render: (value: string) => <StatusTag tone={value === 'SUCCESS' ? 'success' : 'danger'}>{value}</StatusTag> },
                      { title: '摘要', dataIndex: 'summary' },
                    ]}
                  />
                ),
              },
            ]}
          />
        </Panel>
      ) : null}
    </PageContainer>
  )
}
