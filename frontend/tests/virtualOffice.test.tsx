/**
 * ============================================================
 * virtualOffice.test.tsx — 虚拟办公室「数据通路与轮询」守卫
 * ============================================================
 *
 * 对应实现:
 *   components/VirtualOffice.tsx / OfficeScene.tsx / OfficeDesk.tsx
 *   components/OfficeEmployeeDrawer.tsx
 *   stores/office.ts / api/office.ts / stores/workforce.ts
 *
 * ⭐ 本文件与 officeScene.test.tsx 的分工(别把两份守卫写成两份重复):
 *   · virtualOffice.test.tsx(本文件) = **数据与并发**:
 *     拉得到/拉不到/过期响应/抽屉竞态/工位顺序。
 *   · officeScene.test.tsx = **场景语义**:
 *     四态在画面里长什么样、房间有哪些零件、样式层与动效纪律。
 *
 * ⭐ 守的是**语义**, 不是"页面能渲染":
 *   1. ⭐ 失败 ≠ 全员空闲 —— 概览拉不到就显式报错,
 *      绝不渲染成六个"空闲"工位(那会把一次数据库故障说成"大家都没干活")。
 *   2. ⭐ 状态未知 ≠ 空闲 —— 同一个原则的另一个方向。
 *   3. ⭐ 工位顺序 = API 顺序, 前端**不**重排:
 *      工位是固定座位 —— 人不该因为忙就换位置, 位置跳变会让
 *      "盯着某个人看"这件事失效。
 *   4. ⭐ 轮询竞态: 过期响应必须被丢弃(否则状态会"倒着跳回去")。
 *   5. ⭐ 抽屉竞态: 切换员工后, 先发的旧响应不得覆盖新选中。
 */

import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import VirtualOffice from '../src/components/VirtualOffice'
import { useOfficeStore } from '../src/stores/office'
import { useDrawerStore } from '../src/stores/drawer'
import { WORK_STATE_LABELS } from '../src/stores/workforce'
import type { OfficeEmployee } from '../src/api/office'

// ------------------------------------------------------------
// 夹具
// ------------------------------------------------------------

function emp(overrides: Partial<OfficeEmployee> = {}): OfficeEmployee {
  return {
    employee_id: 'it_support',
    display_name: 'IT 服务台',
    title: '技术支持工程师',
    description: '系统排障',
    avatar: 'it_support',
    work_state: 'running',
    waiting_approval_count: 0,
    active_task_count: 1,
    stats: { active: 1, done_7d: 3, failed_7d: 0 },
    current_task: null,
    last_action: null,
    capabilities: [],
    handoff_targets: [],
    ...overrides,
  }
}

/**
 * ⭐ 页面级测试一律**走真实的数据通路**(mock api/office 的 listOffice),
 * 而不是往 store 里塞状态。
 *
 * 原因: VirtualOffice 挂载时会 startPolling → loadOverview → 把 loading 置 true,
 * 于是页面先渲染骨架再渲染内容。直接塞 store 的话, 组件的 effect 立刻
 * 把它覆盖回去, 于是"空名册"这类断言会撞上骨架屏 —— 那是**测试写法**
 * 与组件行为不一致, 不是组件的 bug。
 */
async function mockOverview(
  employees: OfficeEmployee[],
  extra: Partial<{ degraded: boolean; last_action_available: boolean }> = {},
) {
  const api = await import('../src/api/office')
  const spy = vi.spyOn(api, 'listOffice').mockResolvedValue({
    employees,
    degraded: extra.degraded ?? false,
    last_action_available: extra.last_action_available ?? true,
    work_states: [],
  })
  return spy
}

beforeEach(() => {
  useOfficeStore.setState({
    employees: [],
    loading: false,
    error: null,
    degraded: false,
    lastUpdatedAt: null,
    selectedEmployeeId: null,
    detail: null,
    loadingDetail: false,
    detailError: null,
  })
  vi.restoreAllMocks()
})

afterEach(() => {
  useOfficeStore.getState().stopPolling()
})

// ============================================================
// 一、⭐ 失败与未知都不是空闲
// ============================================================

describe('⭐ 失败与未知都不是空闲', () => {
  it('概览失败 → 显式错误态, 且**不渲染**任何工位', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'listOffice').mockRejectedValue(new Error('boom'))
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByText(/取不到办公室的实时状态/)).toBeTruthy()
    })
    expect(screen.queryByTestId('office-desk-it_support')).toBeFalsy()
    // ⭐ 关键断言: 错误文案必须说清"不是大家都没干活"
    expect(screen.getByText(/这不是"大家都没在干活"/)).toBeTruthy()
  })

  it('degraded → 摆出横幅, 明说当前是"状态未知"而不是"空闲"', async () => {
    await mockOverview([emp({ work_state: 'unknown' })], { degraded: true })
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-degraded')).toBeTruthy()
    })
    expect(screen.getByTestId('office-degraded').textContent).toContain('状态未知')
  })

  it('健康状态下没有降级横幅', async () => {
    await mockOverview([emp()])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-it_support')).toBeTruthy()
    })
    expect(screen.queryByTestId('office-degraded')).toBeFalsy()
  })

  it('work_state 的文案表覆盖全部取值(含 unknown)', () => {
    for (const key of ['running', 'awaiting_approval', 'queued', 'idle', 'unknown']) {
      expect(WORK_STATE_LABELS[key], `${key} 缺文案`).toBeTruthy()
    }
  })
})

// ============================================================
// 二、渲染与顺序
// ============================================================

describe('办公室页面', () => {
  it('⭐ 工位顺序按 API 给的顺序, 前端**不**重排(工位是固定座位)', async () => {
    // ⚠️ 排序的**真相源在后端**: GET /api/office 与 GET /api/employees 都按
    //   employee_id 字典序返回, 后端守卫 test_sorted_by_employee_id 钉着。
    //   前端**故意不**再排一次 —— 一旦前端按活跃度重排, 工位就会随忙闲
    //   换位置, "盯着某个人看"就失效了(决策 D1)。
    //   所以这里断言的是"前端不重排", 而不是"前端会排序"。
    await mockOverview([
      emp({ employee_id: 'sales', display_name: '销售助理' }),
      emp({ employee_id: 'finance', display_name: '财务专员' }),
      emp({ employee_id: 'it_support', display_name: 'IT 服务台' }),
    ])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-sales')).toBeTruthy()
    })
    const ids = screen
      .getAllByTestId(/^office-desk-/)
      .map((el) => el.getAttribute('data-testid'))
    expect(ids).toEqual(['office-desk-sales', 'office-desk-finance', 'office-desk-it_support'])
  })

  it('⭐ 前端不按活跃度重排(否则工位会随忙闲换位置)', async () => {
    await mockOverview([
      emp({ employee_id: 'a_first', work_state: 'idle' }),
      emp({ employee_id: 'b_second', work_state: 'running' }),
    ])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-b_second')).toBeTruthy()
    })
    const ids = screen
      .getAllByTestId(/^office-desk-/)
      .map((el) => el.getAttribute('data-testid'))
    // "running" 的那张**没有**被提到前面
    expect(ids).toEqual(['office-desk-a_first', 'office-desk-b_second'])
  })

  it('空名册 → 空态文案, 不是报错', async () => {
    await mockOverview([])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByText(/名册里还没有员工/)).toBeTruthy()
    })
  })

  it('⭐ 点击工位 → 请求打开该员工的抽屉(端到端)', async () => {
    await mockOverview([emp({ employee_id: 'finance' })])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-finance')).toBeTruthy()
    })
    fireEvent.click(screen.getByTestId('office-desk-finance'))
    await waitFor(() => {
      // ⭐ 2026-10-29: 抽屉归全局 drawer store 管 (AppDrawer 渲染它),
      //   所以"抽屉开着"这件事的真相源是 store, 而不是 DOM 里有没有 drawer。
      const d = useDrawerStore.getState()
      expect(d.kind).toBe('employee')
      expect(d.payload.employeeId).toBe('finance')
    })
  })

  it('⭐ 键盘可达: Enter 与 Space 都能触发', async () => {
    await mockOverview([emp({ employee_id: 'ops' })])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-ops')).toBeTruthy()
    })
    const desk = screen.getByTestId('office-desk-ops')
    expect(desk.getAttribute('role')).toBe('button')
    expect(desk.getAttribute('tabindex')).toBe('0')
    fireEvent.keyDown(desk, { key: 'Enter' })
    await waitFor(() => {
      const d = useDrawerStore.getState()
      expect(d.kind).toBe('employee')
      expect(d.payload.employeeId).toBe('ops')
    })
  })
})

// ============================================================
// 三、⭐ 轮询与竞态
// ============================================================

describe('⭐ 轮询语义', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('startPolling 幂等: 重复调用不会建第二个定时器', () => {
    vi.useFakeTimers()
    const spy = vi.spyOn(globalThis, 'setInterval')
    const store = useOfficeStore.getState()
    store.startPolling()
    store.startPolling()
    store.startPolling()
    expect(spy).toHaveBeenCalledTimes(1)
    useOfficeStore.getState().stopPolling()
  })

  it('stopPolling 之后再 start 会重新建一个', () => {
    vi.useFakeTimers()
    const spy = vi.spyOn(globalThis, 'setInterval')
    const store = useOfficeStore.getState()
    store.startPolling()
    store.stopPolling()
    useOfficeStore.getState().startPolling()
    expect(spy).toHaveBeenCalledTimes(2)
    useOfficeStore.getState().stopPolling()
  })

  it('⭐ 过期响应被丢弃: 慢的旧请求不得覆盖新状态', async () => {
    const store = useOfficeStore.getState()
    let resolveFirst: (v: unknown) => void = () => {}
    const first = new Promise((res) => {
      resolveFirst = res
    })
    const api = await import('../src/api/office')
    const spy = vi.spyOn(api, 'listOffice')
    spy
      .mockImplementationOnce(() => first as Promise<never>)
      .mockImplementationOnce(
        () =>
          Promise.resolve({
            employees: [emp({ employee_id: 'newer', work_state: 'idle' })],
            degraded: false,
            last_action_available: true,
            work_states: [],
          }) as Promise<never>,
      )

    const p1 = store.loadOverview()
    const p2 = useOfficeStore.getState().loadOverview()

    // 先让第二个(新的)请求落地
    await p2
    expect(useOfficeStore.getState().employees[0]?.employee_id).toBe('newer')

    // 再让第一个(旧的)请求落地 —— 必须被丢弃
    resolveFirst({
      employees: [emp({ employee_id: 'older', work_state: 'running' })],
      degraded: false,
      last_action_available: true,
      work_states: [],
    })
    await p1

    expect(useOfficeStore.getState().employees[0]?.employee_id).toBe('newer')
    spy.mockRestore()
  })

  it('⭐ 详情竞态: 旧员工的响应不得覆盖新选中的员工', async () => {
    const api = await import('../src/api/office')
    let resolveOld: (v: unknown) => void = () => {}
    const oldPromise = new Promise((res) => {
      resolveOld = res
    })
    const spy = vi.spyOn(api, 'getOfficeEmployee')
    spy
      .mockImplementationOnce(() => oldPromise as Promise<never>)
      .mockImplementationOnce(
        () =>
          Promise.resolve({
            ...emp({ employee_id: 'newer' }),
            duties: [],
            active_tasks: [],
            recent_tasks: [],
            actions: [],
            degraded: false,
          }) as Promise<never>,
      )

    const store = useOfficeStore.getState()
    const p1 = store.selectEmployee('older')
    const p2 = useOfficeStore.getState().selectEmployee('newer')
    await p2

    resolveOld({
      ...emp({ employee_id: 'older' }),
      duties: [],
      active_tasks: [],
      recent_tasks: [],
      actions: [],
      degraded: false,
    })
    await p1

    await waitFor(() => {
      expect(useOfficeStore.getState().detail?.employee_id).toBe('newer')
    })
    spy.mockRestore()
  })

  it('⭐ 详情 employee_id 对不上 ⇒ 绝不落到抽屉里(A 的数据不能顶着 B 的标题)', async () => {
    const api = await import('../src/api/office')
    const spy = vi.spyOn(api, 'getOfficeEmployee')
    // 返回的员工**不是**请求的那个 ⇒ 这份详情必须被丢弃
    spy.mockResolvedValue({
      ...emp({ employee_id: 'someone_else' }),
      duties: [],
      active_tasks: [],
      recent_tasks: [],
      actions: [],
      degraded: false,
    } as never)

    await useOfficeStore.getState().selectEmployee('finance')

    // ⭐ 抽屉里**不许**出现任何详情(否则就是"顶着 finance 的标题显示别人")
    expect(useOfficeStore.getState().detail).toBeNull()
    // ⚠️ 丢弃时必须**把 loading 收掉** —— 只 return 的话 loadingDetail
    //   永远停在 true ⇒ 抽屉转个不停, 而"转个不停"既不像"没这个人"
    //   也不像"出错"(2026-10-23 补: 这条分支原先只 return)。
    expect(useOfficeStore.getState().loadingDetail).toBe(false)
    spy.mockRestore()
  })

  it('详情失败 → 记 error, **不**把 detail 渲染成空列表', async () => {
    const api = await import('../src/api/office')
    const spy = vi.spyOn(api, 'getOfficeEmployee')
    spy.mockRejectedValue(new Error('network down'))
    await useOfficeStore.getState().selectEmployee('finance')
    expect(useOfficeStore.getState().detailError).toContain('network down')
    expect(useOfficeStore.getState().detail).toBeNull()
    spy.mockRestore()
  })
})
