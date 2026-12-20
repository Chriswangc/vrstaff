/** M10 角色整页：权限、数据范围、成员与审计。 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

const adminApi = vi.hoisted(() => ({
  listRoles: vi.fn(),
  listPermissions: vi.fn(),
  listUsers: vi.fn(),
  listTeams: vi.fn(),
  getRoleDataScopes: vi.fn(),
  updateRoleDataScopes: vi.fn(),
  updateRole: vi.fn(),
}))
const intelligenceApi = vi.hoisted(() => ({ listAuditLogs: vi.fn() }))

vi.mock('../src/api/admin', () => adminApi)
vi.mock('../src/api/intelligence', () => intelligenceApi)

const RoleDetailPage = (await import('../src/components/pages/RoleDetailPage')).default

function renderPage(roleId = 'role_auditor') {
  return render(
    <MemoryRouter initialEntries={[`/admin/roles/${roleId}`]}>
      <AntApp>
        <Routes>
          <Route path="/admin/roles/:id" element={<RoleDetailPage />} />
        </Routes>
      </AntApp>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  adminApi.listRoles.mockResolvedValue({
    roles: [{ id: 'role_auditor', name: '审计员', description: '只读审计', is_system: false, permissions: ['audit:read'] }],
  })
  adminApi.listPermissions.mockResolvedValue({
    permissions: [{ id: 'p_audit', code: 'audit:read', description: '查看审计', category: 'system' }],
  })
  adminApi.listUsers.mockResolvedValue({
    users: [
      { id: 'u1', username: 'alice', team_id: 't1', roles: ['role_auditor'], status: 'active', must_change_password: false },
      { id: 'u2', username: 'bob', team_id: null, roles: ['role_admin'], status: 'active', must_change_password: false },
    ],
  })
  adminApi.listTeams.mockResolvedValue({ teams: [{ id: 't1', name: '风控组', description: '' }] })
  adminApi.getRoleDataScopes.mockResolvedValue({
    role_id: 'role_auditor',
    scopes: [{ resource: 'crm.customer', action: 'read', scope_type: 'TEAM' }],
  })
  adminApi.updateRole.mockResolvedValue({ ok: true })
  adminApi.updateRoleDataScopes.mockResolvedValue({ role_id: 'role_auditor', scopes: [] })
  intelligenceApi.listAuditLogs.mockResolvedValue({
    items: [{ id: 1, action: 'admin.role.update', actor_user_id: 'u_admin', resource_type: 'role', resource_id: 'role_auditor', result: 'SUCCESS', summary: '角色权限更新', created_at: '2026-12-21T08:00:00Z' }],
    total: 1,
  })
})

describe('RoleDetailPage · 角色整页', () => {
  it('渲染权限矩阵与数据范围；保存权限提交 permission_ids', async () => {
    renderPage()
    expect(await screen.findByRole('heading', { name: '角色 · 审计员' })).toBeTruthy()
    expect(await screen.findByTestId('role-detail-permissions')).toBeTruthy()
    const checkbox = document.querySelector('input[type="checkbox"]') as HTMLInputElement
    expect(checkbox.checked).toBe(true)
    expect(checkbox.disabled).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: '保存权限' }))
    await waitFor(() => expect(adminApi.updateRole).toHaveBeenCalledWith('role_auditor', { permission_ids: ['p_audit'] }))

    fireEvent.click(screen.getByText('数据范围'))
    expect(await screen.findByTestId('role-detail-scopes')).toBeTruthy()
    expect(screen.getByText('TEAM')).toBeTruthy()
  })

  it('成员页签只列出该角色的用户；审计页签展示该角色记录', async () => {
    renderPage()
    await screen.findByTestId('role-detail-permissions')
    expect(intelligenceApi.listAuditLogs).toHaveBeenCalledWith({ keyword: 'role_auditor' })

    fireEvent.click(screen.getByText('成员 (1)'))
    expect(await screen.findByText('alice')).toBeTruthy()
    expect(screen.queryByText('bob')).toBeNull()

    fireEvent.click(screen.getByText('审计'))
    expect(await screen.findByText('角色权限更新')).toBeTruthy()
    expect(screen.getByText('admin.role.update')).toBeTruthy()
  })

  it('角色不存在时明确显示取不到原因', async () => {
    adminApi.listRoles.mockResolvedValue({ roles: [] })
    renderPage('role_missing')
    expect(await screen.findByText('角色 role_missing 不存在')).toBeTruthy()
  })
})
