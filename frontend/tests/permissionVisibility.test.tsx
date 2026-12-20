/**
 * ============================================================
 * permissionVisibility.test.tsx — 界面显示的权限 == 后端实际生效的
 * ============================================================
 *
 * 缺陷背景 (2026-10-30 批次 8-O):
 *
 *   ① ⭐⭐ 前端按「角色名」判断能力, 后端按「权限码」判断 ⇒ **两套口径**。
 *      角色的形态有两种: 系统角色是短名(admin/editor/viewer),
 *      自定义角色是 role id(role_<hex12>)。
 *      ⇒ 按角色名判时, **自定义角色一个能力都判不出来** ——
 *      管理员给它配了 task:create + action:execute、后端也放行了,
 *      但界面上的「新建任务」「运行」按钮就是不出现。
 *      (这正是 8-M 造出来的自定义角色功能, 在界面层是死的。)
 *
 *   ② ⭐⭐ 角色快照永不刷新: 前端把 user 冻在 localStorage,
 *      而后端每个请求现查 user_roles ⇒ 提权后界面不显示, 降权后界面还在。
 *
 *   ③ ⭐⭐ 角色徽标: 自定义角色显示成一串 role_<hex12>(裸内部标识),
 *      或者干脆一个徽标都没有(看起来像"没有角色")。
 *
 *   ④ ⭐⭐ 通知抽屉把「没权限看」演成「没有待办」(8-F 的性质在第三个渲染点复发)。
 *
 *   ⑤ ⭐⭐ 通知抽屉摊裸 task_id / requested_by / 英文枚举。
 *
 *   ⑥ ⭐ 任务台状态流转显示裸 actor (8-N 修了 2/3 个渲染点, 漏了这个)。
 *
 * ⭐ 断言纪律:
 *   · 断言"**裸 id / 英文枚举 / 错误空态不出现**", 而不是"某个东西出现了" ——
 *     前者对"两者都摆出来"也成立, 后者会被那种写法骗过。
 *   · 能力判断的断言落在**权限码**上, 不写死按钮文案。
 *   · 跨系统校验用**两个独立来源** (后端下发的权限码 vs 界面上看得见的入口)。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

const mockApi = vi.hoisted(() => ({
  listEmployees: vi.fn(),
  listTasks: vi.fn(),
  listApprovals: vi.fn(),
  decideApproval: vi.fn(),
  createTask: vi.fn(),
  runTask: vi.fn(),
  getTaskActions: vi.fn(),
  getTaskEvents: vi.fn(),
}))

/** ⭐ 单独 mock api/client 的 currentUser —— 其余导出保持真的(ApiError 要用)。 */
const mockClient = vi.hoisted(() => ({ currentUser: vi.fn() }))

vi.mock('../src/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/client')>()
  return { ...actual, currentUser: mockClient.currentUser }
})

vi.mock('../src/api/tasks', () => mockApi)

import WorkforceView from '../src/components/WorkforceView'
import NotificationDrawer from '../src/components/NotificationDrawer'
import UserMenu from '../src/components/layout/UserMenu'
import { canSee } from '../src/views'
import { ApiError } from '../src/api/client'
import { useAuthStore, roleLabel, type UserInfo } from '../src/stores/auth'
import { useWorkforceStore } from '../src/stores/workforce'
import type { ApprovalItem, TaskEventItem, TaskItem } from '../src/api/tasks'

// ============================================================
// 夹具
// ============================================================

const RAW_TASK_ID = 'task_8o9f8e7d6c5b4a'
const RAW_USER_ID = 'user_8oa1b2c3d4e5f6'
const RAW_ROLE_ID = 'role_8o0123456789'

/** 自定义角色: roles 里是 id, permissions 里是后端下发的权限码。 */
function customRoleUser(over: Partial<UserInfo> = {}): UserInfo {
  return {
    id: RAW_USER_ID,
    username: 'probe',
    team_id: null,
    roles: [RAW_ROLE_ID],
    permissions: ['task:read', 'task:create', 'action:execute'],
    role_labels: { [RAW_ROLE_ID]: '财务审核员' },
    ...over,
  }
}

function task(over: Partial<TaskItem> = {}): TaskItem {
  return {
    task_id: RAW_TASK_ID,
    title: '8-O 探针任务',
    goal: '',
    acceptance_criteria: '',
    employee_id: 'hr_assistant',
    source: 'manual',
    created_by: RAW_USER_ID,
    parent_task_id: null,
    status: 'PENDING',
    plan_json: '',
    result_json: '',
    conversation_id: null,
    created_at: '2026-10-30T00:00:00+00:00',
    updated_at: '2026-10-30T00:00:00+00:00',
    finished_at: null,
    ...over,
  } as TaskItem
}

function event(over: Partial<TaskEventItem> = {}): TaskEventItem {
  return {
    id: 1,
    task_id: RAW_TASK_ID,
    from_status: 'PENDING',
    to_status: 'PLANNING',
    actor: `user:${RAW_USER_ID}`,
    actor_name: '探针用户',
    reason: '人工推进',
    created_at: '2026-10-30T00:00:00+00:00',
    ...over,
  } as TaskEventItem
}

function approval(over: Partial<ApprovalItem> = {}): ApprovalItem {
  return {
    id: 1,
    task_id: RAW_TASK_ID,
    action_id: 1,
    requested_by: RAW_USER_ID,
    requested_by_name: '探针用户',
    status: 'pending',
    decided_by: null,
    decided_by_name: null,
    decision_note: null,
    decided_at: null,
    expires_at: null,
    created_at: '2026-10-30T00:00:00+00:00',
    task_title: '8-O 探针任务',
    ...over,
  } as ApprovalItem
}

/** 界面上**看得见**的全部文本(含 portal 里的抽屉内容)。 */
function visibleText(): string {
  return document.body.textContent ?? ''
}

function resetStores() {
  useWorkforceStore.setState({
    employees: [],
    tasks: [],
    tasksTotal: 0,
    tasksActiveTotal: 0,
    tasksScope: null,
    approvals: [],
    approvalsTotal: 0,
    // ⭐ 8-P: 审批数带**口径**(approvalsScope) —— 复位时必须一起清
    approvalsScope: null,
    selectedTaskId: null,
    selectedActions: [],
    selectedEvents: [],
    loadingRoster: false,
    loadingTasks: false,
    loadingApprovals: false,
    deciding: null,
    runningTaskId: null,
    // ⭐ 批次 8-T: 错误分域 (rosterError / tasksError / actionError)。
    rosterError: null,
    tasksError: null,
    actionError: null,
    approvalsForbidden: false,
    approvalsLoadError: null,
  })
  useAuthStore.setState({ user: customRoleUser(), mustChangePassword: false })
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  resetStores()
  mockApi.listEmployees.mockResolvedValue({ employees: [] })
  mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
  mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockApi.getTaskActions.mockResolvedValue([])
  mockApi.getTaskEvents.mockResolvedValue([])
})

afterEach(() => {
  cleanup()
})

// ============================================================
// 1. 能力判断: 按权限码, 不按角色名
// ============================================================

describe('能力判断按权限码 (不按角色名)', () => {
  it('⭐⭐⭐ 管理视图按 role:manage 权限码开, 按角色名 **不算**', () => {
    // 后端放行的口径是权限码 ⇒ 前端必须与它一致
    expect(canSee('admin', ['role:manage'])).toBe(true)
    // ⭐ 角色名叫 admin 但**没有**权限码 ⇒ 后端是 403 ⇒ 界面也不该给入口
    expect(canSee('admin', ['admin'])).toBe(false)
    // 自定义角色被授予 role:manage ⇒ 该进得来
    expect(canSee('admin', ['task:read', 'role:manage'])).toBe(true)
  })

  it('⭐⭐⭐ 自定义角色(只有 role id)也能拿到任务台的能力入口', async () => {
    // ⭐ 这是 8-O 的核心症状: 自定义角色的 roles 里是 role_<hex12>,
    //   旧实现按 ['admin','editor'] 判 ⇒ 一个入口都判不出来。
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('8-O 探针任务')).toBeTruthy())
    // 「新建任务」= task:create;「运行」= action:execute —— 都在 permissions 里
    expect(
      visibleText(),
      '自定义角色被授予了 task:create + action:execute, 界面上却没有这些入口 ⇒ 界面与后端脱节',
    ).toContain('新建任务')
    // ⚠️ antd 的双汉字按钮会插一个空格(「运 行」), 所以必须用正则
    expect(
      visibleText(),
      '自定义角色被授予了 action:execute, 界面上却没有「运行」入口 ⇒ 界面与后端脱节',
    ).toMatch(/运\s*行/)
  })

  it('⭐⭐ 没有 task:create ⇒ 「新建任务」入口不出现(别给注定 403 的用户摆按钮)', async () => {
    useAuthStore.setState({
      user: customRoleUser({ permissions: ['task:read'] }),
    })
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('8-O 探针任务')).toBeTruthy())
    expect(visibleText()).not.toContain('新建任务')
  })
})

// ============================================================
// 2. 角色徽标: 显示人名, 不显示 role_<hex12>
// ============================================================

describe('角色徽标显示人名', () => {
  it('⭐⭐⭐ roleLabel 用后端下发的显示名, 解析不出来时回落成引用本身', () => {
    const u = customRoleUser()
    expect(roleLabel(u, RAW_ROLE_ID)).toBe('财务审核员')
    // ⭐ 解析不出来 → 回落成原值(难看但为真), 不编名字
    expect(roleLabel(u, 'role_unknown')).toBe('role_unknown')
  })

  it('⭐⭐⭐ 用户菜单里的角色徽标显示显示名, 不显示裸 role id', async () => {
    useAuthStore.setState({ user: customRoleUser() })

    render(<UserMenu />)
    // antd Dropdown 的菜单**首次展开才渲染**(在 portal 里) ⇒ 必须点开
    fireEvent.click(screen.getByRole('button', { name: /账号/ }))

    await waitFor(() =>
      expect(
        visibleText(),
        '用户菜单里没有出现角色显示名 ⇒ 菜单内容可能根本没展开(断言锚点错了)',
      ).toContain('财务审核员'),
    )
    expect(
      visibleText(),
      '裸 role id 出现在界面上 —— 自定义角色又被显示成内部标识了',
    ).not.toContain(RAW_ROLE_ID)
  })
})

// ============================================================
// 3. 通知抽屉: 三态 (没权限 / 加载失败 / 真的没有)
// ============================================================

describe('通知抽屉的「待我审批」三态', () => {
  const EMPTY_TEXT = '暂无待审批动作。'

  it('⭐⭐⭐ 没权限 ⇒ 显示「你没有审批权限」, 且**不出现**空态', async () => {
    // 后端 403(action:approve 只有 admin) ⇒ 前端拿不到待办。
    // ⚠️ 必须让**接口**真的 403, 不能只往 store 里塞标志 ——
    //   抽屉挂载时会自己 loadApprovals(), 那一趟会把标志重置掉。
    mockApi.listApprovals.mockRejectedValue(
      new ApiError('Missing permission: action:approve', 403),
    )

    render(<NotificationDrawer />)

    await waitFor(() => expect(screen.getByTestId('notification-approvals-forbidden')).toBeTruthy())
    // ⭐ 核心断言: 空态那句**不能**出现 —— 它才是把"无权"演成"没有待办"的那句
    expect(visibleText()).not.toContain(EMPTY_TEXT)
  })

  it('⭐⭐ 加载失败 ⇒ 显示失败态, 且**不出现**空态', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('内部错误', 500))

    render(<NotificationDrawer />)

    await waitFor(() => expect(screen.getByTestId('notification-approvals-load-error')).toBeTruthy())
    expect(visibleText()).not.toContain(EMPTY_TEXT)
  })

  it('⭐⭐ 真的没有待办 ⇒ 空态照常出现(不能把空态一起改没了)', async () => {
    useWorkforceStore.setState({
      approvals: [],
      approvalsForbidden: false,
      approvalsLoadError: null,
    })

    render(<NotificationDrawer />)

    await waitFor(() => expect(visibleText()).toContain(EMPTY_TEXT))
    expect(screen.queryByTestId('notification-approvals-forbidden')).toBeNull()
    expect(screen.queryByTestId('notification-approvals-load-error')).toBeNull()
  })
})

// ============================================================
// 4. 通知抽屉: 不摊内部标识 / 原始枚举
// ============================================================

describe('通知抽屉里的审批条目是人话', () => {
  it('⭐⭐⭐ 标题 / 发起人 / 状态都不得是内部标识或英文枚举', async () => {
    // ⚠️ 必须让接口真的返回这一条 —— 抽屉挂载时会自己 loadApprovals(),
    //   直接往 store 里塞会被那一趟覆盖掉(空数组 ⇒ 列表根本不渲染)。
    mockApi.listApprovals.mockResolvedValue({ approvals: [approval()], total: 1 })

    render(<NotificationDrawer />)

    await waitFor(() => expect(screen.getByText('8-O 探针任务')).toBeTruthy())
    // 状态那一栏在**展开**后才渲染 ⇒ 必须点开那条
    fireEvent.click(screen.getByTestId('notification-approval-1'))

    await waitFor(() =>
      expect(
        visibleText(),
        '状态栏没渲染出来 ⇒ 可能没点开条目(断言锚点错了)',
      ).toContain('待审批'),
    )
    expect(visibleText()).toContain('探针用户')

    expect(
      visibleText(),
      '裸 task_id 出现在通知抽屉里 —— 任务列仍在显示内部标识',
    ).not.toContain(RAW_TASK_ID)
    expect(
      visibleText(),
      '裸 user_id 出现在通知抽屉里 —— 发起人仍在显示内部标识',
    ).not.toContain(RAW_USER_ID)
    expect(
      visibleText(),
      '英文枚举 pending 出现在界面上 —— 原始枚举被当成了人话',
    ).not.toContain('pending')
  })
})

// ============================================================
// 6. 快照刷新: 现查 /me, 不靠重新登录
// ============================================================

describe('角色快照会现查', () => {
  it('⭐⭐⭐ refreshUser 拉 /me 并覆盖本地快照', async () => {
    // ⚠️ refreshUser 先看有没有 access token ⇒ 必须先放一个进去
    localStorage.setItem('vrstaff_access_token', 'probe-token')
    mockClient.currentUser.mockResolvedValue({
      id: RAW_USER_ID,
      username: 'probe',
      team_id: null,
      roles: [RAW_ROLE_ID],
      permissions: ['task:create'],
      role_labels: { [RAW_ROLE_ID]: '财务审核员' },
    })
    // 本地快照是**旧的**(没有权限码)
    useAuthStore.setState({
      user: { id: RAW_USER_ID, username: 'probe', team_id: null, roles: [], permissions: [] },
    })

    await useAuthStore.getState().refreshUser()

    const u = useAuthStore.getState().user
    expect(u?.permissions, 'refreshUser 没把 /me 的权限码写进 store').toContain('task:create')
    expect(u?.role_labels?.[RAW_ROLE_ID], 'refreshUser 没把角色显示名写进 store').toBe('财务审核员')
    localStorage.removeItem('vrstaff_access_token')
  })

  it('⭐⭐ 拉不到 /me 时**保持原样**, 不清空用户(取不到 ≠ 没登录)', async () => {
    localStorage.setItem('vrstaff_access_token', 'probe-token')
    mockClient.currentUser.mockRejectedValue(new ApiError('网络错误', 500))
    useAuthStore.setState({
      user: customRoleUser(),
    })

    await useAuthStore.getState().refreshUser()

    expect(
      useAuthStore.getState().user,
      '拉不到 /me 就把用户清空了 ⇒ 把「取不到」演成了「没登录」',
    ).toBeTruthy()
    expect(useAuthStore.getState().user?.permissions).toContain('task:create')
    localStorage.removeItem('vrstaff_access_token')
  })
})

// ============================================================
// 5. 任务台状态流转: 操作者是人名
// ============================================================

describe('任务台的状态流转时间线', () => {
  it('⭐⭐⭐ 裸 actor 不得出现在界面上 (8-O 补 8-N 的第三个渲染点)', async () => {
    mockApi.listTasks.mockResolvedValue({ tasks: [task()], total: 1, active_total: 1 })
    mockApi.getTaskEvents.mockResolvedValue([event()])

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText('8-O 探针任务')).toBeTruthy())
    fireEvent.click(screen.getByText('8-O 探针任务'))

    await waitFor(() =>
      expect(
        visibleText(),
        '状态流转那一段没渲染出来 ⇒ 可能没点开任务行(断言锚点错了)',
      ).toContain('探针用户'),
    )
    expect(
      visibleText(),
      '裸 actor 出现在任务台的时间线上 —— 内部标识被摊给了读者',
    ).not.toContain(`user:${RAW_USER_ID}`)
  })
})
