/**
 * =================================================================
 * tests/rolePermissions.test.tsx — 角色权限矩阵「不许骗人」守卫 (2026-10-30 批次 8-M)
 * =================================================================
 *
 * ⭐⭐ 本守卫守的是 8-M 的**界面层**: 管理界面里的权限矩阵
 *
 *   · **系统角色 (admin/editor/viewer) 的权限由代码定义** (app/rbac.py),
 *     界面上**不可编辑** —— 8-M 之前它是可以勾的, 存了也生效不了
 *     (那时的真相源是硬编码字典, role_permissions 表根本没参与鉴权),
 *     于是界面许诺了一件做不到的事: "你改了这个矩阵"。
 *   · **自定义角色的权限由 role_permissions 表定义**, 改完**立刻生效**。
 *
 * ⭐ 两层只读, 缺一不可:
 *   ① 前端把勾选框禁用 —— 用户看得见"不可改";
 *   ② 后端拒收系统角色的 permission_ids (409) —— 直调接口也改不了。
 *   只做 ① = "靠前端藏按钮", 8-M 之前 _SYSTEM_ROLE_PERMS 里那条
 *   "审批权与执行权分离" 的注释就是被这种做法坑过。
 *
 * 断言纪律:
 *   · 断言"勾选框是 disabled"(状态), 不写死 class 名;
 *   · 断言"保存系统角色时**没有**提交 permission_ids"(行为), 不断言内部状态;
 *   · 业务文案不写死 (角色名用夹具里的 admin / 自定义角色名)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, waitFor, cleanup } from '@testing-library/react'
import { App as AntApp } from 'antd'
import RoleManager from '../src/components/RoleManager'

// ⚠️⚠️ 只给**本文件**放宽到 20s, 其余文件仍用默认 5s。
//
//   为什么: 本文件渲染的是 antd Table(权限矩阵) —— jsdom 下每次渲染要
//   量滚动条, 单条用例实测 3~5 秒。默认的 5 秒预算在**全量并行**下不够:
//   实测 (2026-10-30 批次 8-P) 全量跑时 4 条各用了 5932~8364ms ⇒ 超时失败;
//   单独跑则 5 条全过 (每条约 3s) ⇒ 是**机器内存压力下的抖动**,
//   不是产品回归 (本批 8-P 没碰管理页与角色矩阵的任何代码)。
//   ⇒ 纪律同 displayNames.test.tsx: 只放宽这一份,
//     真挂死的用例仍然快速暴露, 不会被这个宽松预算掩盖。
vi.setConfig({ testTimeout: 20_000 })

const mockApi = vi.hoisted(() => ({
  listRoles: vi.fn(),
  listPermissions: vi.fn(),
  createRole: vi.fn(),
  updateRole: vi.fn(),
  deleteRole: vi.fn(),
}))

vi.mock('../src/api/admin', () => mockApi)

const ROLES = [
  {
    id: 'role_admin',
    name: 'admin',
    description: '系统管理员',
    is_system: true,
    permissions: ['doc:read:public', 'user:manage'],
  },
  {
    id: 'role_custom_1',
    name: 'auditor',
    description: '自定义角色',
    is_system: false,
    permissions: ['doc:read:public'],
  },
]

const PERMISSIONS = [
  { id: 'perm_doc_read_public', code: 'doc:read:public', description: '读取公开密级', category: 'document' },
  { id: 'perm_user_manage', code: 'user:manage', description: '用户管理', category: 'user' },
]

function checkboxInputs(): HTMLInputElement[] {
  // ⚠️ 必须查 **document** 而不是 render 的 container ——
  //   antd 的 Modal 渲染在 portal 里, 不在 container 子树内。
  return Array.from(document.querySelectorAll('input[type="checkbox"]')) as HTMLInputElement[]
}

function matrix(): HTMLElement | null {
  return document.querySelector('[data-testid="role-perm-matrix"]')
}

describe('角色权限矩阵 —— 只读与可编辑必须如实呈现', () => {
  beforeEach(() => {
    cleanup()
    vi.clearAllMocks()
    mockApi.listRoles.mockResolvedValue({ roles: ROLES })
    mockApi.listPermissions.mockResolvedValue({ permissions: PERMISSIONS })
    mockApi.updateRole.mockResolvedValue({ ok: true })
    mockApi.createRole.mockResolvedValue({ role_id: 'role_new' })
    mockApi.deleteRole.mockResolvedValue({ ok: true })
  })

  it('⭐⭐ 系统角色的权限矩阵**不可勾选** (界面不许许诺做不到的事)', async () => {
    render(
      <AntApp>
        <RoleManager />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('admin', { exact: false })).toBeTruthy())

    screen.getByRole('button', { name: '编辑角色 admin' }).click()

    await waitFor(() => {
      expect(matrix()).toBeTruthy()
    })

    const inputs = checkboxInputs()
    expect(inputs.length).toBeGreaterThan(0)
    // ⚠️ 逐个断言: 只要**有一个**可勾, 用户就会以为"这里能改"
    for (const input of inputs) {
      expect(input.disabled, '系统角色的权限勾选框仍可点 —— 界面在骗人').toBe(true)
    }
  })

  it('⭐ 系统角色编辑弹窗必须说明"权限由代码定义"', async () => {
    render(
      <AntApp>
        <RoleManager />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('admin', { exact: false })).toBeTruthy())
    screen.getByRole('button', { name: '编辑角色 admin' }).click()

    await waitFor(() => {
      expect(screen.getByTestId('role-perm-readonly-note')).toBeTruthy()
    })
  })

  it('⭐⭐ 保存系统角色时**不提交** permission_ids (后端会拒, 前端也别发)', async () => {
    render(
      <AntApp>
        <RoleManager />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('admin', { exact: false })).toBeTruthy())
    screen.getByRole('button', { name: '编辑角色 admin' }).click()

    const dialog = await screen.findByRole('dialog')
    const saveBtn = Array.from(dialog.querySelectorAll('button')).find((b) =>
      (b.textContent || '').includes('保'),
    ) as HTMLButtonElement
    expect(saveBtn, '编辑弹窗里找不到保存按钮').toBeTruthy()
    saveBtn.click()

    await waitFor(() => expect(mockApi.updateRole).toHaveBeenCalled())
    const [roleId, payload] = mockApi.updateRole.mock.calls[0]
    expect(roleId).toBe('role_admin')
    expect(payload, '系统角色仍然提交了 permission_ids').not.toHaveProperty('permission_ids')
  })

  it('⭐ 自定义角色的权限矩阵**可编辑** (它是唯一真正生效的面)', async () => {
    render(
      <AntApp>
        <RoleManager />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('auditor', { exact: false })).toBeTruthy())
    screen.getByRole('button', { name: '编辑角色 auditor' }).click()

    await waitFor(() => {
      expect(matrix()).toBeTruthy()
    })
    const inputs = checkboxInputs()
    expect(inputs.length).toBeGreaterThan(0)
    for (const input of inputs) {
      expect(input.disabled, '自定义角色的权限不可改 —— 那就没人能配权限了').toBe(false)
    }
    expect(screen.queryByTestId('role-perm-readonly-note')).toBeNull()
  })

  it('⭐⭐ 保存自定义角色时**必须提交** permission_ids (否则矩阵改了也不生效)', async () => {
    render(
      <AntApp>
        <RoleManager />
      </AntApp>,
    )
    await waitFor(() => expect(screen.getByText('auditor', { exact: false })).toBeTruthy())
    screen.getByRole('button', { name: '编辑角色 auditor' }).click()

    const dialog = await screen.findByRole('dialog')
    const saveBtn = Array.from(dialog.querySelectorAll('button')).find((b) =>
      (b.textContent || '').includes('保'),
    ) as HTMLButtonElement
    expect(saveBtn).toBeTruthy()
    saveBtn.click()

    await waitFor(() => expect(mockApi.updateRole).toHaveBeenCalled())
    const [roleId, payload] = mockApi.updateRole.mock.calls[0]
    expect(roleId).toBe('role_custom_1')
    expect(payload).toHaveProperty('permission_ids')
    expect(payload.permission_ids).toContain('perm_doc_read_public')
  })
})
