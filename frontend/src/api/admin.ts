/**
 * api/admin.ts — 管理后台 API 客户端
 * 对应后端 backend/app/api/admin.py 的 14 个端点
 */

import { request } from './client'

export interface AdminUser {
  id: string
  username: string
  team_id: string | null
  roles: string[]
  status: string
  must_change_password: boolean
}

export interface AdminRole {
  id: string
  name: string
  description: string
  is_system: boolean
  permissions: string[]
}

export interface AdminTeam {
  id: string
  name: string
  description: string
}

export interface AdminPermission {
  id: string
  code: string
  description: string
  category: string
}

// Users
export async function listUsers() {
  return request<{ users: AdminUser[] }>('/admin/users')
}
export async function createUser(username: string, roleIds: string[], teamId?: string) {
  return request<{ user_id: string; initial_password: string }>('/admin/users', {
    method: 'POST', body: JSON.stringify({ username, role_ids: roleIds, team_id: teamId, must_change_password: false }),
  })
}
/**
 * 更新用户.
 *
 * ⚠️ `team_id` 用 `string | null` 而不是 `string | undefined`:
 *   `undefined` 会被 `JSON.stringify` **整个丢掉** → 后端收不到这个字段 →
 *   团队清空操作被静默吞掉(界面弹「已更新」但团队没变)。
 *   `null` 会被原样发出去 → 后端用 `model_fields_set` 判定"客户端明确要清空"。
 *   后端语义见 backend/app/api/admin.py::update_user。
 */
export async function updateUser(userId: string, data: { role_ids?: string[]; team_id?: string | null; status?: string }) {
  return request<{ ok: boolean }>(`/admin/users/${userId}`, { method: 'PUT', body: JSON.stringify(data) })
}
export async function disableUser(userId: string) {
  return request<{ ok: boolean }>(`/admin/users/${userId}`, { method: 'DELETE' })
}
export async function resetPassword(userId: string) {
  return request<{ initial_password: string }>(`/admin/users/${userId}/reset-password`, { method: 'POST' })
}

// Roles
export async function listRoles() {
  return request<{ roles: AdminRole[] }>('/admin/roles')
}
export async function createRole(name: string, description: string, permissionIds: string[]) {
  return request<{ role_id: string }>('/admin/roles', { method: 'POST', body: JSON.stringify({ name, description, permission_ids: permissionIds }) })
}
export async function updateRole(roleId: string, data: { name?: string; description?: string; permission_ids?: string[] }) {
  return request<{ ok: boolean }>(`/admin/roles/${roleId}`, { method: 'PUT', body: JSON.stringify(data) })
}
export async function deleteRole(roleId: string) {
  return request<{ ok: boolean }>(`/admin/roles/${roleId}`, { method: 'DELETE' })
}

// Permissions
export async function listPermissions() {
  return request<{ permissions: AdminPermission[] }>('/admin/permissions')
}

export interface RoleDataScope {
  resource: string
  action: 'read' | 'write'
  scope_type: 'ALL' | 'TEAM' | 'SELF'
}

export async function getRoleDataScopes(roleId: string) {
  return request<{ role_id: string; scopes: RoleDataScope[] }>(`/admin/roles/${encodeURIComponent(roleId)}/data-scopes`)
}

export async function updateRoleDataScopes(roleId: string, scopes: RoleDataScope[]) {
  return request<{ role_id: string; scopes: RoleDataScope[] }>(`/admin/roles/${encodeURIComponent(roleId)}/data-scopes`, {
    method: 'PUT',
    body: JSON.stringify({ scopes }),
  })
}

// Teams
export async function listTeams() {
  return request<{ teams: AdminTeam[] }>('/admin/teams')
}
export async function createTeam(name: string, description: string) {
  return request<{ team_id: string }>('/admin/teams', { method: 'POST', body: JSON.stringify({ name, description }) })
}
export async function updateTeam(teamId: string, data: { name?: string; description?: string }) {
  return request<{ ok: boolean }>(`/admin/teams/${teamId}`, { method: 'PUT', body: JSON.stringify(data) })
}
export async function deleteTeam(teamId: string) {
  return request<{ ok: boolean }>(`/admin/teams/${teamId}`, { method: 'DELETE' })
}
