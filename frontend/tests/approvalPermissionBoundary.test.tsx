/**
 * ============================================================
 * approvalPermissionBoundary.test.tsx — 审批中心的权限边界
 * ============================================================
 *
 * 守的性质 (2026-10-29 批次 8-F 浏览器级走查实测缺陷):
 *   **"我没权限看" 被演成了 "没有待办"**。
 *
 *   链路:
 *     · GET /api/approvals 需要 `action:approve` —— 只有 admin 有 (app/rbac.py:37)
 *     · editor / viewer 打开审批中心 ⇒ 后端 403
 *     · 前端 api/client.ts 以前抛的是 `new Error(detail)` —— **不带状态码**
 *     · store.loadApprovals catch 之后 approvals 停在初值 []
 *     · 组件把 [] 交给 antd Table ⇒ 渲染空态「当前没有待审批的动作」
 *
 *   ⇒ 用户看到的是"没有需要我批的东西", 于是安心离开。
 *   ⇒ 审批就这么被**静默跳过**了 —— 而"审批"是这套系统最核心的安全承诺。
 *
 * ⭐ 与虚拟办公室那条「unknown 必须存在」是同一族病:
 *   **"算不出来" 与 "算出来是没有" 必须在界面上可区分**。
 *   把「算不出来」画成「一杯热茶」= 把一次数据库故障演成日常。
 *
 * 断言纪律:
 *   · 组件层断言的是**空态文案不出现**(而不是"出现了某个错误文案") ——
 *     前者钉的是**后果**(用户不会误读), 后者钉的是措辞(换个说法就假红)。
 *   · 403 与 500 **必须分开**: 前者是"你没权限", 后者是"取不到"。
 *     两者都退化成空态 = 同一个洞开两次。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import WorkforceView from '../src/components/WorkforceView'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { ApiError, isForbiddenError, request } from '../src/api/client'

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

vi.mock('../src/api/tasks', () => mockApi)

const EMPTY_TEXT = '当前没有待审批的动作'

// ============================================================
// 1. 传输层: 错误必须带 HTTP 状态码
// ============================================================

/** 只实现 request() 用到的那几个字段的假 Response。 */
function fakeResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response
}

describe('API 错误带状态码', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('⭐ 403 时抛出的错误带 status=403, 且 message 是后端原文', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        fakeResponse(403, { detail: 'Missing permission: action:approve' }),
      ),
    )
    await expect(request('/approvals')).rejects.toMatchObject({
      status: 403,
      message: 'Missing permission: action:approve',
    })
  })

  it('⭐ 500 时抛出的错误带 status=500(不是 403)', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => fakeResponse(500, { detail: '内部错误' })))
    await expect(request('/approvals')).rejects.toMatchObject({ status: 500 })
  })

  it('⭐ isForbiddenError 只对 403 为真(普通 Error / 其它状态都不算)', () => {
    expect(isForbiddenError(new ApiError('x', 403))).toBe(true)
    expect(isForbiddenError(new ApiError('x', 500))).toBe(false)
    // ⚠️ 普通 Error 没有 status ⇒ 不该被当成"无权",
    //   否则任何网络抖动都会被演成"你没权限"—— 换一种谎报而已。
    expect(isForbiddenError(new Error('boom'))).toBe(false)
    expect(isForbiddenError(null)).toBe(false)
    expect(isForbiddenError(undefined)).toBe(false)
  })
})

// ============================================================
// 2. store: 403 / 其它错误 / 成功 —— 三条路必须分开
// ============================================================

describe('审批待办的加载结果分流', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useWorkforceStore.setState({
      approvals: [],
      approvalsForbidden: false,
      approvalsLoadError: null,
      loadingApprovals: false,
    })
  })

  it('⭐ 403 ⇒ 标记为"无权", 且**不是**加载错误', async () => {
    mockApi.listApprovals.mockRejectedValue(
      new ApiError('Missing permission: action:approve', 403),
    )
    await useWorkforceStore.getState().loadApprovals()
    const s = useWorkforceStore.getState()
    expect(s.approvalsForbidden).toBe(true)
    expect(s.approvalsLoadError).toBeNull()
    expect(s.loadingApprovals).toBe(false)
  })

  it('⭐ 500 ⇒ 标记为"加载失败", 且**不是**无权', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('内部错误', 500))
    await useWorkforceStore.getState().loadApprovals()
    const s = useWorkforceStore.getState()
    expect(s.approvalsForbidden).toBe(false)
    expect(s.approvalsLoadError).toContain('内部错误')
    expect(s.loadingApprovals).toBe(false)
  })

  it('⭐ 成功 ⇒ 之前那两种"取不到"的状态必须被清掉(一次 403 不能一直挂着)', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
    useWorkforceStore.setState({ approvalsForbidden: true, approvalsLoadError: '旧错误' })
    await useWorkforceStore.getState().loadApprovals()
    const s = useWorkforceStore.getState()
    expect(s.approvalsForbidden).toBe(false)
    expect(s.approvalsLoadError).toBeNull()
  })
})

// ============================================================
// 3. 组件层: 空态文案**不出现**才是关键断言
// ============================================================

function renderApprovals() {
  useAuthStore.setState({
    user: { id: 'u1', username: 'probe', team_id: null, roles: ['admin'] },
  })
  return render(
    <AntApp>
      <WorkforceView initialTab="approvals" />
    </AntApp>,
  )
}

describe('审批中心的界面语义', () => {
  beforeEach(() => {
    cleanup()
    vi.clearAllMocks()
    mockApi.listEmployees.mockResolvedValue({ employees: [] })
    mockApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
    mockApi.getTaskActions.mockResolvedValue([])
    mockApi.getTaskEvents.mockResolvedValue([])
    useWorkforceStore.setState({
      approvals: [],
      approvalsForbidden: false,
      approvalsLoadError: null,
      loadingApprovals: false,
    })
  })

  it('⭐ 403 ⇒ 显示"你没有审批权限", 且**不出现**「当前没有待审批的动作」', async () => {
    mockApi.listApprovals.mockRejectedValue(
      new ApiError('Missing permission: action:approve', 403),
    )
    renderApprovals()
    await waitFor(() => expect(screen.getByTestId('approvals-forbidden')).toBeTruthy())
    // ⭐ 核心断言: 那句空态**不能**出现 —— 它才是把"无权"演成"没有待办"的那句话
    expect(screen.queryByText(EMPTY_TEXT)).toBeNull()
  })

  it('⭐ 500 ⇒ 显示"加载失败", 且**不出现**「当前没有待审批的动作」', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('内部错误', 500))
    renderApprovals()
    await waitFor(() => expect(screen.getByTestId('approvals-load-error')).toBeTruthy())
    expect(screen.queryByText(EMPTY_TEXT)).toBeNull()
  })

  it('⭐ 真的没有待办 ⇒ 空态文案照常出现(不能把空态一起改没了)', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
    renderApprovals()
    await waitFor(() => expect(screen.getByText(EMPTY_TEXT)).toBeTruthy())
    expect(screen.queryByTestId('approvals-forbidden')).toBeNull()
    expect(screen.queryByTestId('approvals-load-error')).toBeNull()
  })
})

// ============================================================
// 4. 接线守卫: 判定点必须**唯一**
// ============================================================

describe('判定点的唯一性', () => {
  it('⭐ store 用共享的 isForbiddenError, 不自己写 status === 403', async () => {
    const fs = await import('node:fs')
    const path = await import('node:path')
    const file = path.resolve(process.cwd(), 'src/stores/workforce.ts')
    const src = fs.readFileSync(file, 'utf-8')
    expect(src).toContain('isForbiddenError')
    // ⚠️ 判定"无权"的写法散落 N 处 = 迟早有一处漏(比如忘了它是 403 还是 500)。
    //   这里只允许 client.ts 里的那个纯函数做判定。
    expect(src).not.toMatch(/status\s*===\s*403/)
  })
})
