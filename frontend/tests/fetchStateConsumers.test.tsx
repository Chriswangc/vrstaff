/**
 * ============================================================
 * fetchStateConsumers.test.tsx — 「取不到」必须显示成「取不到」(8-T 效果层)
 * ============================================================
 *
 * ⭐ 守的是**效果**, 不是机制:
 *   "失败时界面上出现的是「取不到」, 而且**没有**出现「还没有…」" ——
 *   钉的是**用户会怎么读**, 不是源码里写了哪个字符串。
 *
 * ⭐⭐ 为什么要有这一层 (源码层守卫管不到的地方):
 *   源码层能证明「这个文件调用了共享判定」, 但证明不了
 *   **判定接上去之后, 界面真的换了一句话** ——
 *   比如 FetchNotice 渲染成空、或者空态分支把错误分支盖住了。
 *   ⇒ 这一层**渲染真实组件**, 喂真的失败, 看真的 DOM。
 *
 * ⭐ 断言纪律:
 *   · 断言「空态文案**不出现**」, 而不是只断言「错误文案出现了」 ——
 *     前者钉住**后果**(用户不会误读), 后者只是钉住措辞。
 *   · 失败原因**必须能区分**: 名册失败不许把任务台也染成"取不到"。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, waitFor, fireEvent } from '@testing-library/react'
import { App as AntApp } from 'antd'
import FetchNotice from '../src/components/FetchNotice'
import { fetchPhase, FETCH_NOTICE } from '../src/components/fetchState'
import { useWorkforceStore } from '../src/stores/workforce'
import { useExtensionsStore } from '../src/stores/extensions'
import type { OfficeEmployeeDetail } from '../src/api/office'

const mockApi = vi.hoisted(() => ({
  listExtensions: vi.fn(),
  listRoles: vi.fn(),
  listPermissions: vi.fn(),
}))

/**
 * ⭐ trace 账本接口的替身。
 *
 * ⚠️ 为什么单独一份: `../src/api/traces` 被**两个**组件消费 ——
 *   观测页的 TracePanel 与 FinOps 的 LlmCostPanel —— 它们都从这里取降级标志。
 */
const mockTraces = vi.hoisted(() => ({
  getTracesSummary: vi.fn(),
  getLlmCostBreakdown: vi.fn(),
  getTraceRun: vi.fn(),
  // ⭐ 2026-11-23 批次 P2-5: 观测页新增「最近运行」列表 (数据源 /api/traces/recent)。
  //   ⚠️ 这个替身**必须**带它 —— 否则组件里那个调用会变成 undefined,
  //   面板会掉进"取不到"分支, 连带把本页"降级提示只有一条"的断言顶掉。
  getRecentTraces: vi.fn(),
}))

vi.mock('../src/api/extensions', () => ({
  ...mockApi,
  listExtensions: mockApi.listExtensions,
}))
vi.mock('../src/api/admin', () => ({
  ...mockApi,
  listRoles: mockApi.listRoles,
  listPermissions: mockApi.listPermissions,
}))
vi.mock('../src/api/traces', () => ({
  ...mockTraces,
}))

/**
 * ⭐ ChatWindow 在 jsdom 里**极慢**（整文件渲染要 ~60s）⇒ 用替身换掉。
 *   本文件只关心"取不到 vs 没有"这件事, 不关心对话流。
 */
vi.mock('../src/components/ChatWindow', () => ({
  default: () => null,
}))

// 组件在 mount 时自己拉数据 ⇒ 必须动态 import, 让 vi.mock 生效
const ExtensionManager = (await import('../src/components/ExtensionManager')).default
const RoleManager = (await import('../src/components/RoleManager')).default
const ObservabilityPage = (await import('../src/components/pages/ObservabilityPage')).default
const EmployeeWorkspace = (await import('../src/components/EmployeeWorkspace')).default
// ⭐ 抽屉**正文** (不含外壳) —— 8-T 实测踩到: 外壳走 portal, 正文才是内容。
const OfficeEmployeeDetailBody = (await import('../src/components/OfficeEmployeeDrawer'))
  .OfficeEmployeeDetailBody

/**
 * ⭐ 后端**降级**时返回的 trace 汇总 (形状照抄
 *   backend/app/observability/tracer.py::aggregate_traces 的 except 分支)。
 *
 * ⚠️ `cost.priced = true`: 单价没配时前端显示「未配置单价」, 会把「¥0.00」挡在前面 ——
 *   那样"没修好时应该显示 ¥0.00"这条断言就**空跑**了。
 */
const DEGRADED_SUMMARY = {
  degraded: true,
  runs: 0,
  window_days: 7,
  avg_node_ms: 0,
  avg_llm_ms: 0,
  tokens_in: 0,
  tokens_out: 0,
  errors: 0,
  llm_calls: 0,
  llm_calls_exact: 0,
  llm_calls_estimated: 0,
  cost: {
    currency: 'CNY',
    priced: true,
    input_price_per_million: 2,
    output_price_per_million: 8,
    estimated_total: 0,
  },
  citation_cited: 0,
  citation_unknown: 0,
  citation_total: 0,
  citation_compliance_rate: null,
  hallucination_citation_rate: null,
}

const DEGRADED_BREAKDOWN = {
  degraded: true,
  days: 30,
  rows: [],
  totals: { calls: 0, tokens_in: 0, tokens_out: 0, duration_ms: 0, estimated_cost: 0 },
}

function renderWithApp(ui: React.ReactElement) {
  return render(<AntApp>{ui}</AntApp>)
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  // 「最近运行」列表的默认形状: 真的没有 (不是降级) ⇒ 面板显示真空态,
  // 不挂任何 fetch-notice ⇒ 本页关于"降级提示只有一条"的断言仍成立。
  mockTraces.getRecentTraces.mockResolvedValue({ traces: [], degraded: false })
  useWorkforceStore.setState({
    employees: [],
    loadingRoster: false,
    rosterError: null,
    tasksError: null,
    actionError: null,
    loadingTasks: false,
    tasks: [],
    tasksTotal: 0,
    tasksScope: null,
  })
  useExtensionsStore.setState({ extensions: [], loading: false, error: null })
})

afterEach(() => {
  cleanup()
  // ⭐ 还原 spy: 否则本文件里用 vi.spyOn 装的替身会漏到下一个用例
  vi.restoreAllMocks()
})

// ============================================================
// 1. 渲染出口: FetchNotice 的五个相位
// ============================================================

describe('FetchNotice —— 失败与空必须长得不一样', () => {
  it('⭐⭐ error 相位: 标题 + 否定「没有」的说明 + 错误详情 + 重试', () => {
    const onRetry = vi.fn()
    render(
      <FetchNotice
        phase="error"
        error="后端 500"
        onRetry={onRetry}
      />,
    )
    expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    expect(screen.getByText(FETCH_NOTICE.error.title)).toBeTruthy()
    expect(screen.getByText(FETCH_NOTICE.error.hint)).toBeTruthy()
    expect(screen.getByTestId('fetch-notice-detail').textContent).toBe('后端 500')
    // ⚠️ antd 会给**双汉字**按钮插空格(仓库已知坑) ⇒ 用正则匹配, 别用字面量。
    const btn = screen.getByText(/重\s*试/)
    expect(btn).toBeTruthy()
    btn.click()
    expect(onRetry).toHaveBeenCalled()
  })

  it('⭐⭐ degraded 相位: 与 error 的文案**不一样** (降级是"没算出来", 不是"没取到")', () => {
    render(<FetchNotice phase="degraded" />)
    expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('degraded')
    expect(screen.getByText(FETCH_NOTICE.degraded.title)).toBeTruthy()
    // 降级**不是**失败 ⇒ 不许出现"取不到"
    expect(screen.queryByText(FETCH_NOTICE.error.title)).toBeFalsy()
  })

  it('⭐ empty 相位: 显示消费者自己的措辞, 且**没有**「取不到」', () => {
    render(<FetchNotice phase="empty" emptyText="还没有角色。" />)
    expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('empty')
    expect(screen.getByText('还没有角色。')).toBeTruthy()
    expect(screen.queryByText(FETCH_NOTICE.error.title)).toBeFalsy()
  })

  it('⭐ ready / loading 相位: 不渲染任何东西 (加载表现归消费点自己)', () => {
    const { rerender } = render(<FetchNotice phase="ready" />)
    expect(screen.queryByTestId('fetch-notice')).toBeFalsy()
    rerender(<FetchNotice phase="loading" />)
    expect(screen.queryByTestId('fetch-notice')).toBeFalsy()
  })
})

// ============================================================
// 2. store 层: 失败要**分域**, 且不许串台
// ============================================================

describe('错误分域 —— 名册失败不许把任务台也染成"取不到"', () => {
  it('⭐⭐⭐ 名册失败 ⇒ 只有 rosterError 有值, tasksError 仍是 null', async () => {
    const state = useWorkforceStore.getState()
    // 直接驱动 store 的 catch 分支: 让 listEmployees 失败
    const api = await import('../src/api/tasks')
    const spy = vi.spyOn(api, 'listEmployees').mockRejectedValue(new Error('boom'))
    await useWorkforceStore.getState().loadRoster()
    spy.mockRestore()

    const s = useWorkforceStore.getState()
    expect(s.rosterError).toBe('boom')
    expect(s.tasksError, '名册的失败串到了任务域').toBeNull()
    expect(s.employees, '失败时不该把名册清空成"没有员工"').toEqual([])
    expect(fetchPhase({ error: s.rosterError, count: s.employees.length })).toBe('error')
  })
})

// ============================================================
// 3. 消费点效果: 真的渲染, 真的失败, 看真的 DOM
// ============================================================

describe('消费点效果 —— 失败时显示「取不到」, 不显示「还没有…」', () => {
  it('⭐⭐⭐ 拓展清单取不到 ⇒ 表里是「取不到」, 不是「当前领域包没有声明任何 server」', async () => {
    mockApi.listExtensions.mockRejectedValue(new Error('后端 500'))
    renderWithApp(<ExtensionManager />)

    await waitFor(() =>
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error'),
    )
    expect(screen.getByText(FETCH_NOTICE.error.title)).toBeTruthy()
    // ⭐ 关键断言: 空态措辞**不许出现** —— 它是一句关于现实的断言
    expect(screen.queryByText('当前领域包没有声明任何 server。')).toBeFalsy()
    // ⭐ 也不许落回 antd 的默认空态
    expect(screen.queryByText('暂无数据')).toBeFalsy()
  })

  it('⭐⭐⭐ 角色表取不到 ⇒ 表里是「取不到」, 不是「还没有角色」', async () => {
    mockApi.listRoles.mockRejectedValue(new Error('后端 500'))
    mockApi.listPermissions.mockResolvedValue({ permissions: [] })
    renderWithApp(<RoleManager />)

    await waitFor(() =>
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error'),
    )
    expect(screen.getByText(FETCH_NOTICE.error.title)).toBeTruthy()
    expect(screen.queryByText('还没有角色。')).toBeFalsy()
    expect(screen.queryByText('暂无数据')).toBeFalsy()
  })

  it('⭐⭐ 真的没有 ⇒ 空态措辞照常出现 (不能把空态一起改没了)', async () => {
    mockApi.listExtensions.mockResolvedValue({ extensions: [] })
    renderWithApp(<ExtensionManager />)

    await waitFor(() => expect(screen.getByText('当前领域包没有声明任何 server。')).toBeTruthy())
    // 真的没有时**不该**出现「取不到」
    expect(screen.queryByText(FETCH_NOTICE.error.title)).toBeFalsy()
  })
})

// ============================================================
// 4. 降级效果: 算不出来必须显示成"算不出来", 不是 0
// ============================================================

describe('降级效果 —— 算不出来不许显示成 0', () => {
  it('⭐⭐⭐ 账本降级 ⇒ 数字是「—」, 不是 0 (一次故障被读成了"我们没跑过")', async () => {
    mockTraces.getTracesSummary.mockResolvedValue({ ...DEGRADED_SUMMARY })
    mockTraces.getLlmCostBreakdown.mockResolvedValue({ ...DEGRADED_BREAKDOWN })
    renderWithApp(<ObservabilityPage />)

    await waitFor(() =>
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('degraded'),
    )
    // ⭐⭐ 关键格: 「运行数」必须是 "—"
    expect(screen.getByTestId('trace-metric-value-runs').textContent).toBe('—')
    expect(screen.getByTestId('trace-metric-value-llm_calls').textContent).toBe('—')
    // ⭐ 而且必须**说出来** —— 全是 "—" 而没有说明, 用户会以为"一直是 0"
    expect(screen.getByText(FETCH_NOTICE.degraded.title)).toBeTruthy()
  })

  it('⭐⭐ 账本正常 ⇒ 显示真数字, 不显示「—」 (不能把正常也一起降级了)', async () => {
    mockTraces.getTracesSummary.mockResolvedValue({
      ...DEGRADED_SUMMARY,
      degraded: false,
      runs: 42,
      llm_calls: 7,
    })
    mockTraces.getLlmCostBreakdown.mockResolvedValue({
      ...DEGRADED_BREAKDOWN,
      degraded: false,
    })
    renderWithApp(<ObservabilityPage />)

    await waitFor(() =>
      expect(screen.getByTestId('trace-metric-value-runs').textContent).toBe('42'),
    )
    expect(screen.getByTestId('trace-metric-value-llm_calls').textContent).toBe('7')
    // 正常时不该挂降级提示
    expect(screen.queryByTestId('fetch-notice')).toBeFalsy()
  })
})

// ============================================================
// 5. 动作账本: 逐任务的失败必须显示在**那个任务**上
// ============================================================

describe('动作账本 —— 单个任务的动作明细取不到时, 那个任务必须说「取不到」', () => {
  /** ⭐ 一个最小可用的员工 (EmployeeItem 只需要这几个字段渲染)。 */
  function employee() {
    return {
      employee_id: 'it_support',
      display_name: 'IT 支持',
      title: 'IT 支持工程师',
      node: 'it_support',
      handoff_targets: [],
      description: '负责 IT 支持',
      avatar: 'it_support',
    }
  }

  it('⭐⭐⭐ 动作明细取不到 ⇒ 说「取不到」, 不说「还没有执行任何动作」', async () => {
    const api = await import('../src/api/tasks')
    vi.spyOn(api, 'listTasks').mockResolvedValue({
      tasks: [
        {
          task_id: 't1',
          title: '任务一',
          employee_id: 'it_support',
          status: 'running',
        },
      ],
      total: 1,
      active_total: 1,
    } as never)
    vi.spyOn(api, 'getTaskActions').mockRejectedValue(new Error('后端 500'))

    renderWithApp(<EmployeeWorkspace employee={employee() as never} />)

    // 切到「动作账本」页签 (用 role 而不是文案 —— 同名的 Card 标题也在页面上)
    const tab = await screen.findByRole('tab', { name: '动作账本' })
    fireEvent.click(tab)

    // 展开那个任务
    const taskTitle = await screen.findByText('任务一')
    fireEvent.click(taskTitle)

    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())
    expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    // ⭐⭐ 关键: 「这个任务还没有执行任何动作。」是**假话** ——
    //   真相是"没取到", 而不是"没有"。
    expect(
      screen.queryByText('这个任务还没有执行任何动作。'),
      '动作明细取不到时显示了「还没有执行任何动作」⇒ 失败被说成了"没有"',
    ).toBeFalsy()
  })
})

// ============================================================
// 6. 抽屉正文: 载荷**缺字段**时必须显示「取不到」, 不能崩、也不能说「没有」
// ============================================================

describe('抽屉正文 —— 载荷残缺时显示「取不到」, 不崩也不说「没有」', () => {
  /**
   * ⭐ 后端**正常**时的载荷形状 (backend/app/api/tasks.py::office_employee_detail)。
   *
   * ⚠️ 用 satisfies 而不是 as: 少一个字段会被**编译期**抓住, 而不是等渲染时炸。
   */
  function officeDetail() {
    return {
      employee_id: 'finance',
      display_name: '财务专员',
      title: '结算专员',
      description: '报销与结算',
      avatar: 'finance',
      work_state: 'running',
      waiting_approval_count: 0,
      active_task_count: 1,
      stats: { active: 1, done_7d: 3, failed_7d: 0 },
      current_task: null,
      last_action: null,
      capabilities: [],
      handoff_targets: [],
      duties: ['报销单初审'],
      active_tasks: [],
      actions: [],
      recent_tasks: [],
      degraded: false,
    } satisfies OfficeEmployeeDetail
  }

  it('⭐⭐⭐ 载荷缺 active_tasks ⇒ 说「算不出来」, 且**不出现**三段「没有…」', async () => {
    // ⭐ 忠实模拟"后端没下发这个字段": 把这个键**整个删掉**
    //   (设成 undefined 是另一个形状, 不一样)。
    const { active_tasks: _dropped, ...rest } = officeDetail()
    const incomplete = rest as unknown as OfficeEmployeeDetail

    renderWithApp(
      <OfficeEmployeeDetailBody
        detail={incomplete}
        loading={false}
        error={null}
        nameOf={(id: string) => id}
        onRetry={() => {}}
      />,
    )

    // ⭐ 不崩 ⇒ 姓名还在 (崩了的话正文整块白掉, 什么都看不见)
    expect(screen.getByText('财务专员')).toBeTruthy()
    // ⭐ 必须说「算不出来」
    await waitFor(() =>
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('degraded'),
    )
    expect(screen.getByText(FETCH_NOTICE.degraded.title)).toBeTruthy()
    // ⭐⭐ 关键: 三段「没有…」全是假话 —— 真相是"没取到"
    for (const lie of ['没有进行中的任务。', '他还没有执行过任何动作。', '还没有交办过任务。']) {
      expect(
        screen.queryByText(lie),
        `载荷残缺时显示了「${lie}」⇒ 取不到被说成了"没有"`,
      ).toBeFalsy()
    }
  })

  it('⭐⭐ 载荷完整且真的没有 ⇒ 「没有…」照常出现 (不能把正常也一起降级了)', async () => {
    renderWithApp(
      <OfficeEmployeeDetailBody
        detail={officeDetail()}
        loading={false}
        error={null}
        nameOf={(id: string) => id}
        onRetry={() => {}}
      />,
    )
    // ⭐ 正对照: 真的没有 ⇒ 照常说「没有」, 且**不挂**降级提示
    expect(screen.getByText('没有进行中的任务。')).toBeTruthy()
    expect(screen.queryByTestId('fetch-notice')).toBeFalsy()
  })
})
