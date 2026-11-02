/**
 * ============================================================
 * adminIndependentSources.test.tsx — 管理台: 独立的数据源不许绑成一个失败单元
 * ============================================================
 *
 * ⭐⭐⭐ 批次 8-Z 的缺陷 (探针取证, 不是推演):
 *
 *   管理台把**互不依赖**的数据源用 `Promise.all` 绑在一起:
 *     · RoleManager.load()   = Promise.all([listRoles(), listPermissions()])
 *     · UserManager.loadAll() = Promise.all([listUsers(), listRoles(), listTeams()])
 *
 *   ⇒ 权限清单 / 角色清单 / 团队清单任意一个挂了, **整张表**都读不出来:
 *
 *   探针实测 (一次性探针, 收尾已删):
 *     · 探针 1: listRoles **成功返回 2 个角色**, 只因 listPermissions 失败
 *       ⇒ 角色表里那 2 行**不见了**, 界面显示「取不到这份数据 …… 权限清单端点 500」
 *     · 探针 2: listUsers **成功返回 1 个用户**, 只因 listRoles 失败
 *       ⇒ 用户表里那一行**不见了**
 *
 *   ⇒ 两个后果:
 *     ① **可用的数据被绑到了不可用的数据上** —— 管理员以为系统里一个角色/用户
 *        都没有 (后端永远有 admin/editor/viewer) ⇒ 于是去**重建**角色/用户/重置密码;
 *     ② **失败原因指向错的对象** —— 界面标题说的是「角色列表/用户列表」,
 *        真正的失败端点是 `/admin/permissions` / `/admin/roles` ⇒ 排查被引错。
 *
 * ⭐ 守的性质 (效果层, 不是机制):
 *   · **一个端点挂 ⇒ 另一份取到的数据不许被丢弃**;
 *   · **失败原因必须指向它自己**;
 *   · 局部清单挂 ⇒ 只**局部**说明, 整张表照常显示。
 *
 * ⚠️ 断言纪律:
 *   · 断言的是**界面上有没有那行数据** + **有没有说错对象**,
 *     不是"源码里有没有某个字符串";
 *   · 失败态从**接口**制造 (mock reject), 不从 store 里塞 (8-Y §165);
 *   · 正对照必须同时在: 「自己那份挂了 ⇒ 说取不到」那条已由
 *     fetchStateConsumers.test.tsx 守住 ⇒ 本文件只写**新性质**, 不重复。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { FETCH_NOTICE } from '../src/components/fetchState'

const mockApi = vi.hoisted(() => ({
  listUsers: vi.fn(),
  listRoles: vi.fn(),
  listPermissions: vi.fn(),
  listTeams: vi.fn(),
}))

vi.mock('../src/api/admin', () => ({ ...mockApi }))

// 组件在 mount 时自己拉数据 ⇒ 必须动态 import, 让 vi.mock 生效
const RoleManager = (await import('../src/components/RoleManager')).default
const UserManager = (await import('../src/components/UserManager')).default

function renderWithApp(node: React.ReactNode) {
  return render(<AntApp>{node}</AntApp>)
}

const ROLES = [
  { id: 'r_admin', name: '管理员', description: 'd', permissions: ['x:y'], is_system: true },
  { id: 'r_view', name: '只读', description: 'd', permissions: [], is_system: false },
]

const USERS = [
  {
    id: 'u1',
    username: 'zhangsan',
    team_id: 't1',
    roles: ['r_admin'],
    status: 'active',
    must_change_password: false,
  },
]

describe('管理台 · 独立数据源不许绑成一个失败单元 (8-Z)', () => {
  beforeEach(() => {
    cleanup()
    vi.clearAllMocks()
  })
  afterEach(() => cleanup())

  // ============================================================
  // 角色表
  // ============================================================

  it('⭐⭐⭐ 权限清单取不到 ⇒ 角色表**照常显示**角色 (可用的数据不许被丢弃)', async () => {
    mockApi.listRoles.mockResolvedValue({ roles: ROLES })
    mockApi.listPermissions.mockRejectedValue(new Error('权限清单端点 500'))

    renderWithApp(<RoleManager />)
    await waitFor(() => expect(mockApi.listPermissions).toHaveBeenCalled())

    // ⭐ 关键格: 角色清单**取到了** ⇒ 那两行必须在界面上
    await waitFor(() => expect(screen.getByText('管理员', { exact: false })).toBeTruthy())
    expect(screen.getByText('只读', { exact: false })).toBeTruthy()

    // ⭐⭐ 关键格: **不许**把整张表说成「取不到」 —— 那是**角色清单**的失败语义
    expect(
      screen.queryByText(FETCH_NOTICE.error.title),
      '权限清单一挂就把整张角色表说成「取不到」⇒ 可用的数据被丢弃了',
    ).toBeNull()
    expect(screen.queryByText('还没有角色。')).toBeNull()
    expect(screen.queryByText('暂无数据')).toBeNull()
  })

  it('⭐⭐⭐ 权限清单取不到 ⇒ 权限矩阵**说明**取不到, 且**只读** (界面不许许诺做不到的事)', async () => {
    mockApi.listRoles.mockResolvedValue({ roles: ROLES })
    mockApi.listPermissions.mockRejectedValue(new Error('权限清单端点 500'))

    renderWithApp(<RoleManager />)
    await waitFor(() => expect(screen.getByText('管理员', { exact: false })).toBeTruthy())

    // 打开编辑弹窗 (权限矩阵在弹窗里)
    screen.getByRole('button', { name: '编辑角色 管理员' }).click()

    const err = await screen.findByTestId('role-perm-matrix-error')
    expect(err.textContent).toContain('权限清单取不到')

    // ⭐⭐⭐ 界面不许许诺做不到的事: 矩阵必须标成**只读**
    //   ⚠️ 不能断言「勾选框都 disabled」—— 权限清单取不到时**根本没有勾选框**
    //   ⇒ 那个断言是**空断言** (0 个 input ⇒ 循环空跑 ⇒ 恒绿) ⇒ 必须改用
    //   **矩阵自己的只读标志**来断言 (data-readonly)。
    const matrix = screen.getByTestId('role-perm-matrix')
    expect(
      matrix.getAttribute('data-readonly'),
      '权限清单取不到, 矩阵却没标成只读 ⇒ 界面在许诺"还能改"',
    ).toBe('true')

    // ⭐⭐ 而且**不许**留下任何**可勾**的框 (勾一个空清单 = 许诺做不到的事)
    const enabled = Array.from(
      matrix.querySelectorAll('input[type="checkbox"]:not([disabled])'),
    ) as HTMLInputElement[]
    expect(
      enabled.length,
      '权限清单取不到, 矩阵里却还有可勾选的框 ⇒ 用户能勾一份根本不存在的清单',
    ).toBe(0)
  })

  // ============================================================
  // 用户表
  // ============================================================

  it('⭐⭐⭐ 角色清单取不到 ⇒ 用户表**照常显示**用户 (可用的数据不许被丢弃)', async () => {
    mockApi.listUsers.mockResolvedValue({ users: USERS })
    mockApi.listRoles.mockRejectedValue(new Error('角色清单端点 500'))
    mockApi.listTeams.mockResolvedValue({ teams: [{ id: 't1', name: 'IT 支持组' }] })

    renderWithApp(<UserManager />)
    await waitFor(() => expect(mockApi.listRoles).toHaveBeenCalled())

    // ⭐ 关键格: 用户清单**取到了** ⇒ 那一行必须在界面上
    await waitFor(() => expect(screen.getByText('zhangsan')).toBeTruthy())

    // ⭐⭐ 关键格: **不许**把整张表说成「取不到」
    expect(
      screen.queryByText(FETCH_NOTICE.error.title),
      '角色清单一挂就把整张用户表说成「取不到」⇒ 可用的数据被丢弃了',
    ).toBeNull()
    expect(screen.queryByText('暂无数据')).toBeNull()
  })

  it('⭐⭐ 团队清单取不到 ⇒ 只**局部**说明「团队清单取不到」', async () => {
    // ⚠️ 只让**团队清单**失败 (角色清单成功) ⇒ 这条守卫与上面那条
    //   的失败端点**完全不相交** ⇒ 一条变异只打红一条用例 (1:1 可达)。
    mockApi.listUsers.mockResolvedValue({ users: USERS })
    mockApi.listRoles.mockResolvedValue({ roles: ROLES })
    mockApi.listTeams.mockRejectedValue(new Error('团队清单端点 500'))

    renderWithApp(<UserManager />)

    const partial = await screen.findByTestId('user-admin-partial-error')
    // ⭐ 失败原因必须**指向它自己**
    expect(partial.textContent).toContain('团队清单取不到')
    // ⭐⭐ 局部说明**不许**说成「用户列表取不到」(那会指错对象)
    expect(partial.textContent).not.toContain('用户列表取不到')
  })
})
