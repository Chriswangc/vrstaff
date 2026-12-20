/**
 * =================================================================
 * approvalCountUnknown.test.tsx — 「取不到」不许被渲染成「0」
 *                                (2026-11-02 批次 8-AA)
 * =================================================================
 *
 * ⭐⭐⭐ 缺陷背景 (探针取证, 不是推演):
 *
 *   `pendingApprovalCount()` 是「待批 N」这个数的**唯一**判定 (8-P),
 *   它保证「口径不是 pending 就不显示」+「没取过就不显示」。
 *   ⚠️ 但它**只判口径, 不判失败** ——
 *     loadApprovals 失败时, store 把 approvalsTotal **清零**,
 *     却**仍然记着** approvalsScope ⇒ 本函数返回 **0**
 *     ⇒ 「审批端点挂了」被渲染成「没有待批」。
 *
 *   探针实测 (500 与 403 各一次):
 *     {"approvalsTotal":0,"approvalsScope":{"status":"pending"},
 *      "approvalsLoadError":"E2E 注入的故障","pendingApprovalCount":0}
 *     ⇒ 三个消费点(FAB 角标 / 通知抽屉区段标题 / 审批中心页签)
 *       **全部**渲染成「没有徽标」——
 *       而徽标空着 = 与「真的是 0」**完全一样** ⇒ 审批被**静默跳过**。
 *     (探针 P3: FAB 的 sup 节点数 = 0, 角标文字 = "")
 *
 * ⭐⭐⭐ 为什么要分成「没取过」与「取不到」**两个状态**:
 *   两者都让「这个数显示不出来」, 但含义相反 ——
 *     · 「没取过」 ⇒ 无话可说 (还没试过, 不该挂任何标记)
 *     · 「取不到」 ⇒ **必须说出来** (用户需要知道审批被漏掉了)
 *   ⇒ 一个 number|null 分不开 ⇒ 消费点只能把两者当同一件事:
 *     要么拿「没取过」当「取不到」(挂一个无意义的标记),
 *     要么拿「取不到」当「没取过」(= 本批修掉的缺陷)。
 *
 * ⭐⭐ 断言纪律:
 *   · 断言**界面上的效果**(有一枚问号徽标 / 没有数字 0),
 *     不是"源码里出现了某个字符串"。
 *   · 否定式断言必须**排在肯定式之后** ⇒ 先把状态等定, 再断言"没有"。
 *   · **正对照必须有**: 「真的是 0」与「没取过」两条,
 *     否则"把所有空徽标都换成问号"的改动也能让前几条全绿。
 *   · 前置条件必须先断言(确实失败了 / 确实加载成功了),
 *     否则后面的断言可能**空跑**(8-W 的教训)。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'

// ⭐⭐ 本文件有**组件级**用例(渲染整套 antd 组件 + 一张任务台)⇒ 单条 2~4 秒。
vi.setConfig({ testTimeout: 20_000 })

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

// ⭐ 重组件的 import 写在**文件顶层** ⇒ 成本记在 collect 阶段,
//   而不是记进某条用例的 testTimeout (8-W 实测: 重 import 写在用例体内
//   ⇒ 那 4 秒算进用例预算 ⇒ 全量并行下它就是最先超时的那一条)。
import NotificationBell from '../src/components/layout/NotificationBell'
import NotificationDrawer from '../src/components/NotificationDrawer'
import WorkforceView from '../src/components/WorkforceView'
import { useWorkforceStore, pendingApprovalCount } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { ApiError } from '../src/api/client'
import { badgeText } from './helpers/countBadge'

// ============================================================
// 夹具
// ============================================================

function resetStore() {
  useWorkforceStore.setState({
    employees: [],
    tasks: [],
    tasksTotal: 0,
    tasksActiveTotal: 0,
    tasksScope: null,
    approvals: [],
    approvalsTotal: 0,
    approvalsScope: null,
    loadingRoster: false,
    loadingTasks: false,
    loadingApprovals: false,
    rosterError: null,
    tasksError: null,
    actionError: null,
    approvalsForbidden: false,
    approvalsLoadError: null,
  })
  useAuthStore.setState({
    user: { id: 'user_admin', username: 'admin', team_id: null, roles: ['admin'] },
  })
}

/** 界面上**看得见**的全部文本。 */
function visibleText(): string {
  return document.body.textContent ?? ''
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  resetStore()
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
// 1. 规则层: 「取不到」必须返回 null, 不是 0
// ============================================================

describe('「待批 N」的三态 (8-AA)', () => {
  it('⭐⭐⭐ 取不到(500 / 403) ⇒ 「待批 N」返回 null(不是 0)', async () => {
    // — 500 分支 —
    mockApi.listApprovals.mockRejectedValue(new ApiError('E2E 注入的故障', 500))
    await useWorkforceStore.getState().loadApprovals()
    const s500 = useWorkforceStore.getState()
    // ⭐ 前置条件: 确实取不到了 (否则下面的断言可能空跑)
    expect(s500.approvalsLoadError, '500 没有进失败态 ⇒ 前置条件不成立').toBeTruthy()
    expect(
      pendingApprovalCount(s500),
      '500 取不到时返回了 0 ⇒ 「接口挂了」被渲染成「没有待批」⇒ 审批被静默跳过',
    ).toBeNull()

    // — 403 分支 (「你没权限」与「服务端挂了」是两句话, 但**同样算不出来**) —
    mockApi.listApprovals.mockRejectedValue(new ApiError('无权', 403))
    await useWorkforceStore.getState().loadApprovals()
    const s403 = useWorkforceStore.getState()
    expect(s403.approvalsForbidden, '403 没有进失败态 ⇒ 前置条件不成立').toBe(true)
    expect(
      pendingApprovalCount(s403),
      '403 取不到时返回了 0 ⇒ 「你没权限看」被渲染成「没有待批」',
    ).toBeNull()
  })

  it('⭐⭐ 口径不是 pending ⇒ 仍然 null(8-P 的回归护栏)', () => {
    expect(
      pendingApprovalCount({
        approvalsTotal: 5,
        approvalsScope: { status: 'approved' },
        approvalsForbidden: false,
        approvalsLoadError: null,
      }),
      '口径是 approved 却返回了数 ⇒ 界面会把它标成「待批」',
    ).toBeNull()
  })
})

// ============================================================
// 2. 消费点效果: 「取不到」必须**看得见**
// ============================================================

describe('「取不到」在界面上必须看得见 (8-AA)', () => {
  it('⭐⭐⭐ 通知 FAB: 取不到 ⇒ 显示问号徽标(不是一枚消失的徽标)', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('E2E 注入的故障', 500))
    await useWorkforceStore.getState().loadApprovals()
    expect(useWorkforceStore.getState().approvalsLoadError).toBeTruthy()

    render(
      <AntApp>
        <NotificationBell />
      </AntApp>,
    )

    const fab = screen.getByTestId('notification-bell')
    // ⭐⭐ 关键格: 角标位置必须**有东西** —— 徽标空着 = 与「真的是 0」不可区分
    await waitFor(() =>
      expect(
        screen.getByTestId('unknown-count-badge'),
        '审批取不到时 FAB 角标整枚消失 ⇒ 用户读成「没有待批」⇒ 审批被静默跳过',
      ).toBeTruthy(),
    )
    // ⭐⭐ 而且它必须是**问号**(仓库已有的「算不出来」语言), 不是数字 0
    expect(badgeText(screen.getByTestId('unknown-count-badge'))).toBe('?')
    expect(badgeText(fab)).not.toBe('0')
  })

  it('⭐⭐ 通知 FAB: 真的是 0 ⇒ 不显示问号(正对照)', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
    await useWorkforceStore.getState().loadApprovals()
    // ⭐ 前置条件: 确实加载成功且总数就是 0
    expect(useWorkforceStore.getState().approvalsLoadError).toBeNull()
    expect(useWorkforceStore.getState().approvalsTotal).toBe(0)

    render(
      <AntApp>
        <NotificationBell />
      </AntApp>,
    )

    const fab = screen.getByTestId('notification-bell')
    await waitFor(() => expect(useWorkforceStore.getState().approvalsScope).not.toBeNull())
    // ⭐ 真的是 0 ⇒ 徽标不显示数字(antd 规则), 但**绝不许**显示问号
    expect(badgeText(fab)).toBe('')
    expect(
      screen.queryByTestId('unknown-count-badge'),
      '真的是 0 却挂上了问号 ⇒ 「正常」被误读成「不知道」',
    ).toBeNull()
  })

  it('⭐⭐⭐ 通知抽屉 · 待我审批: 取不到 ⇒ 显示问号徽标', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('E2E 注入的故障', 500))
    await useWorkforceStore.getState().loadApprovals()
    expect(useWorkforceStore.getState().approvalsLoadError).toBeTruthy()

    render(
      <AntApp>
        <NotificationDrawer />
      </AntApp>,
    )

    await waitFor(() =>
      expect(
        screen.getByTestId('unknown-count-badge'),
        '审批取不到时通知抽屉的「待我审批」区段没有任何未知标记 ⇒ 与「待批 0」不可区分',
      ).toBeTruthy(),
    )
    expect(badgeText(screen.getByTestId('unknown-count-badge'))).toBe('?')
  })

  it('⭐⭐⭐ 审批中心页签: 取不到 ⇒ 显示问号徽标', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('E2E 注入的故障', 500))

    render(
      <AntApp>
        <WorkforceView />
      </AntApp>,
    )

    await waitFor(() =>
      expect(
        screen.getByTestId('unknown-count-badge'),
        '审批取不到时审批中心页签没有任何未知标记 ⇒ 与「待批 0」不可区分',
      ).toBeTruthy(),
    )
    expect(badgeText(screen.getByTestId('unknown-count-badge'))).toBe('?')
  })

  it('⭐⭐ 通知 FAB: 没取过 ⇒ 不显示问号(首屏不该挂一个问号)', async () => {
    // 「没取过」= 从没加载过审批端点 (审批只在打开抽屉/进审批中心时才被调用)
    expect(useWorkforceStore.getState().approvalsScope).toBeNull()

    render(
      <AntApp>
        <NotificationBell />
      </AntApp>,
    )

    const fab = screen.getByTestId('notification-bell')
    // ⭐ 「没试过」无话可说 ⇒ 不挂问号 (否则首屏永远挂着一个问号 ⇒ 噪音)
    expect(
      screen.queryByTestId('unknown-count-badge'),
      '从没取过却挂上了问号 ⇒ 「没试过」被说成了「取不到」',
    ).toBeNull()
    expect(badgeText(fab)).toBe('')
  })
})

// ============================================================
// 3. 同族第二处: 名册取不到不许说成「没有」
// ============================================================

describe('通知抽屉 · 员工动态 (8-AA 同族)', () => {
  it('⭐⭐⭐ 通知抽屉 · 员工动态: 名册取不到 ⇒ 说「取不到」, 不说「没有员工在推进任务」', async () => {
    // ⭐ 失败态要**从接口制造** (mock reject) + **走 store 的真实失败路径**,
    //   不是直接塞一个标志位 —— 组件挂载时会自己重拉数据, 直接塞 store 会被覆盖。
    //   ⚠️ 通知抽屉**自己不拉名册**(名册由左栏 30s 轮询拉) ⇒ 这里必须显式驱动一次。
    mockApi.listEmployees.mockRejectedValue(new Error('E2E 注入的名册故障'))
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
    await useWorkforceStore.getState().loadRoster()
    // ⭐ 前置条件: 名册确实取不到了 (否则下面的断言可能空跑)
    expect(useWorkforceStore.getState().rosterError, '名册没有进失败态 ⇒ 前置条件不成立').toBeTruthy()

    render(
      <AntApp>
        <NotificationDrawer />
      </AntApp>,
    )

    await waitFor(() =>
      expect(
        screen.getByTestId('notification-roster-load-error'),
        '名册取不到时抽屉没有进入失败态 ⇒ 前置条件不成立',
      ).toBeTruthy(),
    )
    // ⭐⭐ 关键格: 「没有员工在推进任务」是**假话** ——
    //   真相是"没取到", 不是"都没有"(与办公室页 unknown ≠ idle 同款纪律)
    expect(
      visibleText(),
      '名册取不到时说了「没有员工在推进任务」⇒ 把故障演成了日常',
    ).not.toContain('名册轮询里没有员工在推进任务')
  })
})
