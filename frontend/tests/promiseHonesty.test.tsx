/**
 * ============================================================
 * promiseHonesty.test.tsx — 界面不许许诺做不到的事
 * ============================================================
 *
 * 缺陷背景 (2026-10-30 批次 8-P):
 *
 *   ① ⭐⭐⭐ 文档管理器的「文件夹权限分组」下拉**选了不起作用**
 *      (表格的 dataSource 根本不按 permGroup 过滤), 而三个份数
 *      (78 / 24 / 19) 是**写死的** —— 后端既没有分组, 也没有"份数"。
 *      ⇒ 用户以为自己在缩小范围, 于是**漏看文档**。
 *
 *   ② ⭐⭐⭐ 转人工卡片的「新建工单」按钮**没有 onClick 也没有 href**
 *      ⇒ 死按钮(点了什么都不会发生); 而后端 profile 的 next_steps
 *        还承诺"或在【拓展】页新建工单", 而那一页只有「添加扩展源」。
 *
 *   ③ ⭐⭐⭐ 「完成 / 失败」统计的窗口写死三处, **两个渲染点**各写一份
 *      (名册卡 / 办公室抽屉) ⇒ 改后端窗口只改得到一半。
 *
 *   ④ ⭐⭐ 转人工的响应时限有**三份副本** ⇒ 界面显示的可能是后端
 *      **已经不承诺**的那句话。
 *
 *   ⑤ ⭐⭐ 审批待办数没有**口径** ⇒ 「待批 N」可能指向另一个集合的数。
 *
 *   ⑥ ⭐⭐ 观测面板的快照写着**会腐化的实测数** ⇒ 拿过期成绩当现状。
 *
 *   ⑦ ⭐⭐ 通知 FAB 与通知抽屉在同一帧各调一次 loadApprovals()
 *      ⇒ 开一次抽屉打**两次** GET /api/approvals。
 *
 *   ⑧ ⭐ 「权限」段的两个开关是纯前端 state, 却**没挂演示档角标**。
 *
 * ⭐ 断言纪律:
 *   · 断言"**不该出现的没出现**"(死按钮 / 写死份数 / 写死时限),
 *     而不是"某个东西出现了" —— 前者对"两者都摆出来"也成立。
 *   · 数字口径一律**从后端给的 window_days 推**, 不写死 7 / 30。
 *   · 并发去重断言"**恰好 N 次**", 不是"请求成功"。
 *   · 组件挂载时会自己重拉数据 ⇒ 夹具必须 mock **接口**返回值,
 *     直接往 store 里塞会被覆盖。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, act } from '@testing-library/react'
import { App as AntApp } from 'antd'

const mockTasksApi = vi.hoisted(() => ({
  listEmployees: vi.fn(),
  listTasks: vi.fn(),
  listApprovals: vi.fn(),
  decideApproval: vi.fn(),
  createTask: vi.fn(),
  runTask: vi.fn(),
  getTaskActions: vi.fn(),
  getTaskEvents: vi.fn(),
}))

const mockDocumentsApi = vi.hoisted(() => ({
  getDocuments: vi.fn(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
}))

vi.mock('../src/api/tasks', () => mockTasksApi)
vi.mock('../src/api/documents', () => mockDocumentsApi)

import DocumentManager from '../src/components/DocumentManager'
import RetrievalConfigDrawer from '../src/components/RetrievalConfigDrawer'
import EmployeesRoster from '../src/components/EmployeesRoster'
import { OfficeEmployeeDetailBody } from '../src/components/OfficeEmployeeDrawer'
import MessageDock from '../src/components/MessageDock'
import NotificationDrawer from '../src/components/NotificationDrawer'
import { TransferHandoff } from '../src/components/TransferHandoff'
import { useWorkforceStore, pendingApprovalCount } from '../src/stores/workforce'
import { useDrawerStore } from '../src/stores/drawer'
import type { EmployeeItem } from '../src/api/tasks'
import type { OfficeEmployeeDetail } from '../src/api/office'
import type { TransferInfo } from '../src/stores/chat'

// ============================================================
// 夹具
// ============================================================

/** ⭐ 一个**不像** 7 的窗口 —— 写死 7 的断言在窗口恰好是 7 时会假绿。 */
const PROBE_WINDOW_DAYS = 23

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'probe_emp',
    display_name: '探针员工',
    title: '探针岗',
    avatar: 'probe',
    description: '专门用来验证窗口口径的探针',
    status: 'idle',
    capabilities: [],
    mcp_servers: [],
    handoff_targets: [],
    stats: {
      active: 0,
      done_7d: 4,
      failed_7d: 0,
      window_days: PROBE_WINDOW_DAYS,
    },
    ...over,
  } as EmployeeItem
}

function officeDetail(over: Partial<OfficeEmployeeDetail> = {}): OfficeEmployeeDetail {
  return {
    employee_id: 'probe_emp',
    display_name: '探针员工',
    title: '探针岗',
    avatar: 'probe',
    description: '探针',
    work_state: 'idle',
    waiting_approval_count: 0,
    active_task_count: 0,
    stats: {
      active: 0,
      done_7d: 4,
      failed_7d: 2,
      window_days: PROBE_WINDOW_DAYS,
    },
    current_task: null,
    last_action: null,
    capabilities: [],
    handoff_targets: [],
    duties: [],
    active_tasks: [],
    recent_tasks: [],
    actions: [],
    degraded: false,
    ...over,
  } as OfficeEmployeeDetail
}

function transfer(over: Partial<TransferInfo> = {}): TransferInfo {
  return {
    toAgent: 'IT 服务台',
    fromRole: '知识管家',
    reason: '探针',
    hotline: '6000',
    hours: '工作时间 9:00-18:00',
    slaText: '受理人会在 41 分钟内（紧急故障 17 分钟）与您联系',
    at: Date.now(),
    ...over,
  }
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
  useDrawerStore.setState({ kind: null, payload: {} })
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  resetStores()
  mockTasksApi.listEmployees.mockResolvedValue({ employees: [] })
  mockTasksApi.listTasks.mockResolvedValue({ tasks: [], total: 0, active_total: 0 })
  mockTasksApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
  mockTasksApi.getTaskActions.mockResolvedValue([])
  mockTasksApi.getTaskEvents.mockResolvedValue([])
  mockDocumentsApi.getDocuments.mockResolvedValue({ documents: [] })
})

afterEach(() => {
  cleanup()
})

// ============================================================
// 1. 文档管理器: 不许摆一个选了不起作用的筛选器
// ============================================================

describe('文档管理器的分组筛选', () => {
  it('⭐⭐⭐ 分组那一段不许有下拉, 且不得出现写死的份数', async () => {
    render(
      <AntApp>
        <DocumentManager />
      </AntApp>,
    )

    const strip = await screen.findByTestId('kb-meta-strip')
    const text = strip.textContent ?? ''

    // ⭐ 写死的份数: 后端既没有分组, 也没有"份数"这个概念
    expect(
      text,
      '文档管理器出现了写死的份数 ⇒ 那些数字是编的',
    ).not.toMatch(/\d+\s*份/)
    // ⭐ 选了不起作用的筛选器: antd Select 渲染成 combobox
    expect(
      strip.querySelectorAll('[role="combobox"]').length,
      '分组那一段里还有下拉框 ⇒ 它过滤不了任何东西, 却让用户以为在缩小范围',
    ).toBe(0)
  })

  it('⭐⭐ 那一段必须**如实说明**它做不到什么(不是沉默)', async () => {
    render(
      <AntApp>
        <DocumentManager />
      </AntApp>,
    )

    const strip = await screen.findByTestId('kb-meta-strip')
    expect(
      strip.textContent ?? '',
      '文档管理器没有如实说明「后端暂无分组能力」⇒ 用户既不知道能按分组看, 也不知道不能',
    ).toContain('后端暂无分组能力')
    // ⭐ 演示档必须带角标(真实与演示在 UI 上必须可区分)
    expect(
      strip.querySelector('[data-testid="demo-badge"]'),
      '分组那一段没有演示档角标 ⇒ 演示数据被摆成了真实能力',
    ).toBeTruthy()
  })
})

// ============================================================
// 2. 权限段: 纯前端 state 必须挂演示档角标
// ============================================================

describe('检索配置抽屉的演示档标注', () => {
  it('⭐⭐⭐ 「权限」段必须有演示档角标', async () => {
    render(
      <AntApp>
        <RetrievalConfigDrawer />
      </AntApp>,
    )

    const panel = await screen.findByTestId('retrieval-config')
    // 找到「权限」那一段的标题节点, 断言它旁边有角标
    const labels = Array.from(panel.querySelectorAll('div')).filter(
      (el) => el.textContent?.trim().startsWith('权限') && el.children.length <= 3,
    )
    expect(labels.length, '没找到「权限」段的标题 ⇒ 断言锚点漂移(可能改名了)') .toBeGreaterThan(0)

    const withBadge = labels.some(
      (el) => el.querySelector('[data-testid="demo-badge"]') !== null,
    )
    expect(
      withBadge,
      '「权限」段没有演示档角标 ⇒ 那两个开关是纯前端 state, 却摆成了真实配置',
    ).toBe(true)
  })
})

// ============================================================
// 3. 名册 / 办公室抽屉: 窗口必须来自后端
// ============================================================

describe('统计窗口来自后端', () => {
  it('⭐⭐⭐ 名册卡显示后端给的窗口天数', async () => {
    mockTasksApi.listEmployees.mockResolvedValue({
      employees: [employee()],
    })

    render(
      <AntApp>
        <EmployeesRoster />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByTestId('employee-card-probe_emp')).toBeTruthy())
    const text = visibleText()
    expect(
      text,
      '名册卡没有按后端给的窗口显示 ⇒ 界面挂着一个自己写死的窗口',
    ).toContain(`${PROBE_WINDOW_DAYS} 日完成`)
    // ⭐ 写死的窗口不许出现
    expect(text, '界面上出现了写死的「7 日完成」').not.toMatch(/\b7\s*日完成/)
  })

  it('⭐⭐⭐ 窗口拿不到 ⇒ 那两项**不显示**(窗口未知就报未知)', async () => {
    // ⚠️ 必须 mock 接口返回 —— 直接改 store 会被组件挂载时的那一趟覆盖掉
    mockTasksApi.listEmployees.mockResolvedValue({
      employees: [
        employee({
          stats: { active: 0, done_7d: 4, failed_7d: 0 } as EmployeeItem['stats'],
        }),
      ],
    })

    render(
      <AntApp>
        <EmployeesRoster />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByTestId('employee-card-probe_emp')).toBeTruthy())
    const text = visibleText()
    expect(
      text,
      '窗口拿不到却显示出了完成数 ⇒ 那是个**不知道口径**的数',
    ).not.toMatch(/\d+\s*日完成/)
  })

  it('⭐⭐⭐ 办公室抽屉显示后端给的窗口天数', async () => {
    // ⚠️ 8-W: 渲染**正文** (OfficeEmployeeDetailBody), 不再渲染自带外壳的
    //   OfficeEmployeeDrawer —— 那个外壳是死代码 (生产零引用), 已删。
    //   本条守的是"抽屉正文里那个窗口数", 正文才是显示它的地方。
    render(
      <AntApp>
        <OfficeEmployeeDetailBody
          detail={officeDetail()}
          loading={false}
          error={null}
          nameOf={(id: string) => id}
          onRetry={() => undefined}
        />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByText(`${PROBE_WINDOW_DAYS} 日完成`)).toBeTruthy())
    const text = visibleText()
    expect(
      text,
      '办公室抽屉没有按后端给的窗口显示 ⇒ 第二个渲染点还在写死',
    ).toContain(`${PROBE_WINDOW_DAYS} 日完成`)
    expect(text, '界面上出现了写死的「7 日完成」').not.toMatch(/\b7\s*日完成/)
  })
})

// ============================================================
// 4. 转人工卡片: 时限来自后端, 且没有死按钮
// ============================================================

describe('转人工卡片', () => {
  it('⭐⭐⭐ 时限显示的是后端下发的那句', () => {
    const t = transfer()
    render(<TransferHandoff transfer={t} />)

    expect(
      visibleText(),
      '转人工卡片没显示后端下发的时限 ⇒ 前端在显示自己写死的那句',
    ).toContain(t.slaText as string)
  })

  it('⭐⭐ 后端没给时限 ⇒ **不显示**任何时限(不回落成写死的一句)', () => {
    render(<TransferHandoff transfer={transfer({ slaText: undefined })} />)

    const text = visibleText()
    expect(
      text,
      '后端没下发时限, 界面却显示了一句 ⇒ 显示的是后端没承诺过的话',
    ).not.toMatch(/\d+\s*分钟/)
  })

  it('⭐⭐⭐ 卡片里不许有死按钮(既无 onClick 也无 href)', () => {
    render(<TransferHandoff transfer={transfer()} />)

    // ⭐ 转人工卡片此前有一个「新建工单」按钮: 没有 onClick 也没有 href
    //   ⇒ 点了什么都不会发生, 而后端 profile 还承诺那个入口存在。
    expect(
      visibleText(),
      '转人工卡片里还有「新建工单」⇒ 死按钮, 而界面上根本没有那个入口',
    ).not.toContain('新建工单')

    // ⭐ 正向: 唯一剩下的按钮是能打的(有 href)
    const tel = document.querySelector('a[href^="tel:"]')
    expect(tel, '转人工卡片没有可点击的热线入口 ⇒ 用户被转交后无事可做').toBeTruthy()
  })
})

// ============================================================
// 5. 审批待办: 去重 + 口径
// ============================================================

describe('审批待办的在飞去重', () => {
  it('⭐⭐⭐ 开一次通知抽屉只打**一次** /api/approvals', async () => {
    // ⚠️ 用一个**不立刻 resolve** 的 promise: 真实浏览器里第二个调用
    //   (抽屉挂载)发生在第一个请求还在飞的时候 ⇒ 才测得到"并发合并"。
    let release: (v: { approvals: []; total: number }) => void = () => undefined
    mockTasksApi.listApprovals.mockImplementation(
      () => new Promise((resolve) => { release = resolve }),
    )

    function Host() {
      const kind = useDrawerStore((s) => s.kind)
      return (
        <>
          <MessageDock />
          {kind === 'notification' && <NotificationDrawer />}
        </>
      )
    }

    render(
      <AntApp>
        <Host />
      </AntApp>,
    )

    fireEvent.click(screen.getByTestId('message-dock-fab'))

    await waitFor(() => expect(mockTasksApi.listApprovals).toHaveBeenCalled())
    // 等抽屉挂载完(它自己也会拉一次)
    await waitFor(() => expect(screen.getByTestId('notification-drawer')).toBeTruthy())

    expect(
      mockTasksApi.listApprovals.mock.calls.length,
      '开一次通知抽屉打了多次 /api/approvals ⇒ 通知 FAB 与抽屉各拉一次',
    ).toBe(1)

    release({ approvals: [], total: 0 })
  })

  it('⭐⭐ 顺序请求照发(去重只合并并发, 不卡住刷新)', async () => {
    mockTasksApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })

    await useWorkforceStore.getState().loadApprovals()
    await useWorkforceStore.getState().loadApprovals()

    expect(
      mockTasksApi.listApprovals.mock.calls.length,
      '顺序两次请求被合并成一次 ⇒ 审批完一条之后界面永远停在第一帧',
    ).toBe(2)
  })
})

describe('「待批 N」的口径', () => {
  // ⭐⭐⭐ 批次 8-AA: 参数多了两个**失败标志**(8-AA 补的) ——
  //   「取不到」也必须返回 null(算不出来 ≠ 算出来是 0),
  //   所以这两个字段是**必填**: 少传一个 ⇒ 类型就报错 ⇒ 不会有人悄悄漏掉它。
  const OK = { approvalsForbidden: false, approvalsLoadError: null }

  it('⭐⭐⭐ 口径是 pending 才显示这个数', () => {
    expect(
      pendingApprovalCount({ ...OK, approvalsTotal: 5, approvalsScope: { status: 'pending' } }),
      '口径就是 pending, 却拿不到待批数',
    ).toBe(5)
  })

  it('⭐⭐⭐ 口径不是 pending ⇒ 返回 null(不显示另一个集合的数)', () => {
    expect(
      pendingApprovalCount({ ...OK, approvalsTotal: 5, approvalsScope: { status: 'approved' } }),
      '口径是 approved 却返回了数 ⇒ 界面会把它标成「待批」',
    ).toBeNull()
  })

  it('⭐⭐ 口径未知(还没取过)⇒ 返回 null(算不出来 ≠ 算出来是 0)', () => {
    expect(
      pendingApprovalCount({ ...OK, approvalsTotal: 0, approvalsScope: null }),
      '口径未知却返回了数 ⇒ 显示的是来源不明的数',
    ).toBeNull()
  })

  it('⭐⭐⭐ 口径对不上时, 通知抽屉不显示「待批」那个数', async () => {
    mockTasksApi.listApprovals.mockResolvedValue({ approvals: [], total: 9 })

    render(
      <AntApp>
        <NotificationDrawer />
      </AntApp>,
    )

    await waitFor(() => expect(screen.getByTestId('notification-drawer')).toBeTruthy())
    // 组件自己拉的是 pending ⇒ 口径是 pending ⇒ 此时**应该**显示
    await waitFor(() =>
      expect(visibleText(), '拉的是 pending 却没显示待批数').toMatch(/待我审批\s*\(?9\)?|9/),
    )

    // ⭐ 现在把口径改成 approved(模拟"有人加载了另一个集合")
    act(() => {
      useWorkforceStore.setState({
        approvalsTotal: 9,
        approvalsScope: { status: 'approved' },
      })
    })

    await waitFor(() =>
      expect(
        visibleText(),
        '口径已经是 approved, 界面上却还挂着那个数 ⇒ 显示的是另一个集合的总数',
      ).not.toMatch(/待我审批\s*\(?9\)?/),
    )
  })
})

// ============================================================
// 6. 观测面板: 快照不许有会腐化的实测数
// ============================================================

describe('观测面板的快照', () => {
  it('⭐⭐⭐ 快照里不许出现实测成绩(passed / 准确率 / 裸百分比)', async () => {
    // 这条断言落在**源码**上: 快照是模块级常量, 渲染出来也只是几行字,
    // 而"有没有腐化的数字"必须在**常量本身**上判断。
    const { readFileSync } = await import('node:fs')
    const path = await import('node:path')
    const file = path.resolve(process.cwd(), 'src/components/pages/ObservabilityPage.tsx')
    const raw = readFileSync(file, 'utf-8')
    // 剥掉注释 —— 否则注释里写的"此前腐化到 2717 passed"会假红
    const src = raw.replace(/\/\/[^\n]*|\/\*[\s\S]*?\*\//g, '')

    const start = src.indexOf('const GOLDEN_SNAPSHOT')
    const end = src.indexOf('function GuardsPanel')
    expect(start, '快照常量找不到了 ⇒ 断言锚点漂移').toBeGreaterThan(-1)
    expect(end, '快照常量找不到了 ⇒ 断言锚点漂移').toBeGreaterThan(start)
    const snapshot = src.slice(start, end)

    expect(snapshot, '快照里出现了 pytest 的实测数 ⇒ 面板会拿过期成绩当现状').not.toMatch(
      /passed|skipped/,
    )
    expect(snapshot, '快照里出现了评测成绩 ⇒ 那是某一轮的分数, 不是真值也不是门槛').not.toMatch(
      /准确率|覆盖率|脱敏率/,
    )
    // ⭐ 裸百分比 = 成绩; 带 ≥ 的 = 门槛。
    //   ⚠️ 不能用负向回顾查 (?<!≥): 那个写法在 "≥95%" 上会从 "5" 起步匹配
    //   ⇒ 门槛被误判成成绩(实测踩到)。改成"看匹配前面是不是 ≥"。
    const bare: string[] = []
    for (const m of snapshot.matchAll(/\d+(?:\.\d+)?\s*%/g)) {
      if (snapshot.slice(0, m.index).trimEnd().endsWith('≥')) continue
      bare.push(m[0])
    }
    expect(bare, '快照里出现了裸百分比 ⇒ 那是成绩(门槛要写成 ≥95%)').toEqual([])
  })
})
