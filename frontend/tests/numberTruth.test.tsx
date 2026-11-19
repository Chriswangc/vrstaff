/**
 * ============================================================
 * numberTruth.test.tsx — 界面上的数字必须是真的 (批次 8-U · 前端层)
 * ============================================================
 *
 * ⭐⭐⭐ 本文件守的是什么:
 *   **界面上每一个数字都必须指向一个后端算出来的真值**, 而不是
 *   "这一页有几条" 拿来当总数, 也不是写死的字面量。
 *
 *   8-U 实测到 5 条真缺陷, 全是同一个形状:
 *     ① 办公室抽屉标题写「任务 (20)」—— 那 20 是 recent_tasks 这一**页**
 *        的长度; 这位员工其实有 137 条任务。
 *     ② 「N 名员工正在执行任务」把**等审批**的人算成在忙 —— 名册口径是
 *        "有没有非终态任务"(含 WAITING_APPROVAL), 办公室口径把等审批单列
 *        ⇒ 同一个人, 两处互相打架, 两处都在说谎。
 *     ③ 图谱抽屉「关联节点 (50)」—— 那个 50 是 LIMIT 50 的**截顶**。
 *     ④ active_task_count 被 limit 封顶 ⇒ 数据量一涨, 数字永久停在上限。
 *     ⑤ 编排页标题写死「真实 22 节点快照 · 7 岗位 / 任务 9 态状态机」
 *        —— 拓扑或状态机一改, 界面就在说一件**已经不成立**的事。
 *
 * ⭐⭐ 三条判据纪律(本文件全部遵守):
 *
 *   ① **注入不同的真值, 才能区分"实时算"与"写死"**。
 *      编排页那两条用的是**替身拓扑**(3 节点 / 1 岗位 / 3 个状态标签):
 *      若产品写死了 22/7/9, 界面会显示 22/7/9 而真值是 3/1/3 ⇒ **红**。
 *      ⚠️ 直接拿真拓扑断言"标题里的数 == DAG_NODES.length"是**空判据** ——
 *        今天真拓扑恰好是 22, 写死的 22 与实时算的 22 **无法区分**。
 *
 *   ② **效果层 + 源码层配对**。
 *      效果层(渲染出来的字)抓"数字错了"; 源码层抓"根本没用那个真值"。
 *      只守否定式(源码里不许出现字面量 22)会被"整段删掉"骗过
 *      (8-S 教训) ⇒ 必须同时守肯定式(源码里**真的**读了这个真值)。
 *
 *   ③ **正对照必须有**。
 *      每条"不该这样显示"的旁边都要有一条"该这样显示", 否则一个
 *      "把所有数字都换成同一个值"的改动也能让前几条全绿。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

// ============================================================
// 模块替身 (必须在被测组件 import 之前声明)
// ============================================================

/**
 * ⭐⭐ 替身拓扑: **故意与真拓扑不同** (3 节点 / 1 岗位)。
 *
 * ⇒ 写死 22/7 的实现会显示 22/7, 而真值是 3/1 ⇒ 这条断言能区分。
 */
vi.mock('../src/components/pages/dagTopology', () => ({
  DAG_NODES: [
    { id: 'n1', label: '替身节点一', type: 'agent', x: 0, y: 0 },
    { id: 'n2', label: '替身节点二', type: 'employee', x: 0, y: 0 },
    { id: 'n3', label: '替身节点三', type: 'planner', x: 0, y: 0 },
  ],
  DAG_EDGES: [],
  DAG_LEGEND: [],
}))

/** 画布本体与任务台在单测里不需要(也不该)把重量拖进来。 */
vi.mock('../src/components/pages/DagCanvas', () => ({ default: () => null }))
vi.mock('../src/components/WorkforceView', () => ({ default: () => null }))

/**
 * ⭐ 替身状态标签表: 只留 3 个状态(真表是 9 个)。
 *
 * ⇒ 「任务 N 态状态机」写死 9 的话会红; 实时算的话会是 3。
 */
vi.mock('../src/stores/workforce', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/stores/workforce')>()
  return {
    ...actual,
    // ⚠️ 故意只给 3 个 —— Record<TaskStatus, string> 是**全量**类型,
    //   而这里要的就是"少几个" ⇒ 必须 cast(不能用 satisfies:
    //   satisfies 正是为了禁止这种"少字段", 而这里少字段正是被测语义)。
    STATUS_LABELS: {
      PENDING: '待执行',
      EXECUTING: '执行中',
      DONE: '已完成',
    } as unknown as typeof actual.STATUS_LABELS,
  }
})

import OrchestrationPage from '../src/components/pages/OrchestrationPage'
import AppDrawer from '../src/components/AppDrawer'
import MessageDock from '../src/components/MessageDock'
import { buildNeighborTotalText } from '../src/components/graphNeighborTitle'
import { useDrawerStore } from '../src/stores/drawer'
import { useOfficeStore } from '../src/stores/office'
import { useNavigationStore } from '../src/stores/navigation'
import { useWorkforceStore } from '../src/stores/workforce'
import type { OfficeEmployeeDetail } from '../src/api/office'
import type { EmployeeItem } from '../src/api/tasks'

const SRC = join(__dirname, '..', 'src')

/**
 * ⭐⭐ 去掉**行注释**再比对。
 *
 * 为什么: 「旧口径不许再出现」这类否定式断言, 若不剥注释, 会把
 * **记录历史的那句注释**当成代码 —— 而那句注释恰恰是**该保留**的
 * (它讲清了"以前是 status === busy, 现在是 work_state === running")。
 * ⇒ 否定式断言必须只对**代码**生效。
 */
function stripLineComments(src: string): string {
  return src
    .split('\n')
    .map((line) => {
      const at = line.indexOf('//')
      return at === -1 ? line : line.slice(0, at)
    })
    .join('\n')
}

// ============================================================
// 夹具
// ============================================================

/**
 * ⭐ 用 `satisfies` 而不是 `as`(8-T 纪律): 少一个字段会被**编译期**抓住,
 *   而不是等到渲染时炸 ⇒ 夹具不会静默地缺字段。
 */
function employee(
  overrides: Partial<EmployeeItem> & { work_state: EmployeeItem['work_state'] },
): EmployeeItem {
  return {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '结算专员',
    node: '财务专员',
    handoff_targets: [],
    description: '报销与结算',
    avatar: 'finance',
    ...overrides,
  }
}

function detail(overrides: Partial<OfficeEmployeeDetail> = {}): OfficeEmployeeDetail {
  const base = {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '结算专员',
    description: '报销与结算',
    avatar: 'finance',
    work_state: 'running',
    waiting_approval_count: 0,
    active_task_count: 25,
    stats: { active: 25, done_7d: 3, failed_7d: 0 },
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
  return { ...base, ...overrides }
}

/** 造 N 条"最近任务"(抽屉里的任务列表)。 */
function recentTasks(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    task_id: `t-${i}`,
    title: `任务-${i}`,
    goal: '',
    acceptance_criteria: '',
    employee_id: 'finance',
    source: 'manual',
    created_by: 'u1',
    parent_task_id: null,
    status: 'DONE' as const,
    plan_json: '{}',
    result_json: '{}',
    conversation_id: null,
    created_at: '2026-10-31T00:00:00Z',
    updated_at: '2026-10-31T00:00:00Z',
    finished_at: '2026-10-31T00:00:00Z',
  }))
}

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  useOfficeStore.setState({
    employees: [],
    detail: null,
    loadingDetail: false,
    detailError: null,
    selectedEmployeeId: null,
  })
  useNavigationStore.setState({ pendingView: null, pendingEmployeeId: null })
  useWorkforceStore.setState({ employees: [], rosterError: null })
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.restoreAllMocks()
})

// ============================================================
// 一、编排页: 标题里的数字必须**实时算** (不是写死的)
// ============================================================

describe('⭐⭐ 编排页标题的数字必须实时算 (批次 8-U)', () => {
  it('⭐⭐⭐ 节点数与岗位数来自**拓扑本身**, 不是写死的字面量', () => {
    render(<OrchestrationPage />)

    const text = document.body.textContent ?? ''
    // ⭐ 替身拓扑是 3 节点 / 1 岗位 ⇒ 写死 22/7 的话这里会红
    expect(text, '节点数不是从拓扑算的 ⇒ 标题在说一件不成立的事').toContain('真实 3 节点快照')
    expect(text, '岗位数不是从拓扑算的 ⇒ 标题在说一件不成立的事').toContain('1 岗位')
    // ⭐⭐ 旧值不得出现 —— 只断言新值的话, "两个都写"也能绿
    expect(text, '旧的写死节点数还在界面上').not.toContain('真实 22 节点快照')
  })

  it('⭐⭐⭐ UX-v4: 节点数分说**真节点**与**入口标记**(22 里有 2 个不是真节点)', () => {
    render(<OrchestrationPage />)

    const text = document.body.textContent ?? ''
    // ⭐ 替身拓扑 3 个节点全是真节点(没有 type==='entry') ⇒ 入口标记数 = 0
    expect(text, '入口标记数不是从拓扑算的 ⇒ 标题在说一件不成立的事').toContain('画布另含 0 个入口标记')
  })

  it('⭐⭐⭐ 任务状态机的"态数"来自状态标签表, 不是写死的 9', () => {
    render(<OrchestrationPage initialTab="tasks" />)

    const text = document.body.textContent ?? ''
    // ⭐ 替身状态表是 3 个 ⇒ 写死 9 的话这里会红
    expect(text, '态数不是从状态表算的 ⇒ 标题在说一件不成立的事').toContain('任务 3 态状态机')
    expect(text, '旧的写死态数还在界面上').not.toContain('任务 9 态状态机')
  })

  it('⭐⭐ 源码层配对: 标题**真的**读了拓扑与状态表 (不只是 import)', () => {
    const src = readFileSync(join(SRC, 'components', 'pages', 'OrchestrationPage.tsx'), 'utf8')
    // ⭐ 肯定式: 必须有**表达式**在用 DAG_NODES —— 只有 import 行不算
    expect(
      src,
      'OrchestrationPage 里没有 DAG_NODES 的表达式用法 ⇒ 标题的数字可能又变回写死了',
    ).toMatch(/DAG_NODES\s*\.\s*filter\(/)
    expect(src, 'OrchestrationPage 里没有 STATUS_LABELS 的用法').toMatch(/STATUS_LABELS/)
  })
})

// ============================================================
// 二、办公室抽屉: 任务标题里的数必须是**真总数**
// ============================================================

describe('⭐⭐ 办公室抽屉的任务标题 (批次 8-U)', () => {
  it('⭐⭐⭐ 真总数 25 / 这一页 20 ⇒ 必须**分开说**, 不许只说 20', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(
      detail({ task_total: 25, recent_tasks: recentTasks(20) }),
    )

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText(/共 25 条/)).toBeTruthy()
    })
    const text = document.body.textContent ?? ''
    expect(text, '没有说清楚"只显示了最近多少条"').toContain('显示最近 20 条')
    // ⭐⭐ 旧写法只说 (20) ⇒ 这句假话不许再出现
    expect(text, '标题只说了这一页的 20 条 ⇒ 那不是总数').not.toContain('任务 (20)')
  })

  it('⭐⭐ 总数 == 显示条数 ⇒ 不啰嗦, 但仍然说"共 N 条"', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(
      detail({ task_total: 20, recent_tasks: recentTasks(20) }),
    )

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText(/共 20 条/)).toBeTruthy()
    })
  })

  it('⭐⭐ 后端没下发总数 ⇒ 退回显示条数, 且**不许**编一个"共 N 条"', async () => {
    const api = await import('../src/api/office')
    // ⚠️ 故意**不给** task_total(旧后端 / 降级)
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(
      detail({ recent_tasks: recentTasks(20) }),
    )

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText('财务专员')).toBeTruthy()
    })
    const text = document.body.textContent ?? ''
    expect(text, '后端没给总数却宣称了一个总数').not.toContain('共 20 条')
  })

  it('⭐⭐ 降级 ⇒ 标题只说「任务」, 不带任何数字 (8-T 纪律的延续)', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(
      detail({ degraded: true, task_total: 25, recent_tasks: recentTasks(20) }),
    )

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText('财务专员')).toBeTruthy()
    })
    const text = document.body.textContent ?? ''
    expect(text, '降级时宣称了任务总数 ⇒ 一次故障被说成了"他有 25 条任务"').not.toContain(
      '共 25 条',
    )
  })
})

// ============================================================
// 三、FAB: 「正在执行任务」只数**真的在执行**的人
// ============================================================

describe('⭐⭐ 通知 FAB 的「正在执行任务」口径 (批次 8-U)', () => {
  it('⭐⭐⭐ 等审批的人**不算**在执行', () => {
    useWorkforceStore.setState({
      employees: [
        employee({ employee_id: 'finance', work_state: 'running' }),
        employee({ employee_id: 'ops', work_state: 'awaiting_approval' }),
        employee({ employee_id: 'sales', work_state: 'queued' }),
      ],
    })

    render(<MessageDock />)
    const text = document.querySelector('.msgdock-sr')?.textContent ?? ''

    expect(text, '等审批/排队的人被算成"正在执行任务" ⇒ 口径分裂').toContain(
      '1 名员工正在执行任务',
    )
    expect(text, '等审批/排队的人被算成"正在执行任务"').not.toContain('2 名员工')
    expect(text, '等审批/排队的人被算成"正在执行任务"').not.toContain('3 名员工')
  })

  it('⭐⭐ 全员等审批 ⇒ 说"暂无员工在执行任务", 不许说有人在忙', () => {
    useWorkforceStore.setState({
      employees: [
        employee({ employee_id: 'ops', work_state: 'awaiting_approval' }),
        employee({ employee_id: 'sales', work_state: 'awaiting_approval' }),
      ],
    })

    render(<MessageDock />)
    const text = document.querySelector('.msgdock-sr')?.textContent ?? ''

    expect(text).toContain('暂无员工在执行任务')
    expect(text, '全员等审批却说有人在执行').not.toContain('正在执行任务')
  })

  it('⭐⭐ 全员状态未知 ⇒ 必须说"不知道", 不许说"没人" (8-T 纪律)', () => {
    useWorkforceStore.setState({
      employees: [employee({ employee_id: 'ops', work_state: 'unknown' })],
    })

    render(<MessageDock />)
    const text = document.querySelector('.msgdock-sr')?.textContent ?? ''

    expect(text, '"算不出来"被说成了"没人在忙"').toContain('状态未知')
    expect(text, '"算不出来"被说成了"没人在忙"').not.toContain('暂无员工在执行任务')
  })

  it('⭐⭐ 正对照: 全员空闲 ⇒ 说"暂无员工在执行任务"', () => {
    useWorkforceStore.setState({
      employees: [employee({ employee_id: 'ops', work_state: 'idle' })],
    })

    render(<MessageDock />)
    const text = document.querySelector('.msgdock-sr')?.textContent ?? ''

    expect(text).toContain('暂无员工在执行任务')
  })
})

// ============================================================
// 四、图谱: 关联节点的数必须是**真总数**, 截断了要说出来
// ============================================================

describe('⭐⭐ 图谱关联节点的标题 (批次 8-U)', () => {
  it('⭐⭐⭐ 真总数 137 / 只显示 50 ⇒ 必须说清"只显示前 50 条"', () => {
    const text = buildNeighborTotalText({ shown: 50, total: 137 })
    expect(text).toBe('共 137 条 · 只显示前 50 条')
  })

  it('⭐⭐ 正对照: 总数 == 显示条数 ⇒ 不啰嗦', () => {
    const text = buildNeighborTotalText({ shown: 20, total: 20 })
    expect(text).toBe('共 20 条')
  })

  it('⭐⭐ 后端没下发总数 ⇒ 只说显示条数, **不许编**一个"共 N 条"', () => {
    const text = buildNeighborTotalText({ shown: 20, total: null })
    expect(text).toBe('20')
    expect(text, '编了一个不存在的总数').not.toContain('共')
  })

  it('⭐⭐ 源码层配对: GraphView **真的**读了 neighbors_total (不只是 import)', () => {
    const src = readFileSync(join(SRC, 'components', 'GraphView.tsx'), 'utf8')
    // ⭐ 肯定式: 属性取值表达式(`.neighbors_total`), import 行不算
    expect(
      src,
      'GraphView 里没有 neighbors_total 的取值表达式 ⇒ 标题可能又变回显示条数',
    ).toMatch(/\.\s*neighbors_total/)
  })
})

// ============================================================
// 五、通知抽屉的「员工动态」: 同一套口径
// ============================================================

describe('⭐⭐ 通知抽屉的「员工动态」口径 (批次 8-U)', () => {
  it('⭐⭐⭐ 只列**正在推进**的人, 不把等审批的人算进去', () => {
    const src = readFileSync(join(SRC, 'components', 'NotificationDrawer.tsx'), 'utf8')
    // ⭐ 肯定式: 过滤表达式本身, import 行不算
    expect(
      src,
      'NotificationDrawer 里没有 work_state === \'running\' 的过滤 ⇒ 等审批的人被列成了"在推进"',
    ).toMatch(/work_state\s*===\s*'running'/)
    // ⭐⭐ 旧口径不许再出现(它是这次修掉的缺陷本体)
    //   ⚠️ 只对**代码**判 —— 注释里那句 `status === 'busy'` 是在**记录历史**,
    //   恰恰是该保留的(不剥注释就会把它当成"缺陷还在")。
    expect(stripLineComments(src), '旧的 status === busy 口径还在 ⇒ 等审批的人又被算成在推进').not.toMatch(
      /status\s*===\s*'busy'/,
    )
  })
})
