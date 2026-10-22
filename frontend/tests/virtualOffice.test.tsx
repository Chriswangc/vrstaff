/**
 * ============================================================
 * virtualOffice.test.tsx — 虚拟办公室守卫
 * ============================================================
 * 对应实现:
 *   components/VirtualOffice.tsx / OfficeDeskCard.tsx / OfficeEmployeeDrawer.tsx
 *   stores/office.ts / api/office.ts / theme/semantic.ts
 *
 * ⭐ 本文件守的是**语义**, 不是"页面能渲染":
 *
 *   1. 四态映射 —— 执行中/等审批/排队待跑/空闲, 各有各的视觉。
 *      错一个, 整个功能就在骗人: 把"等审批"画成"在忙"是最典型的形态。
 *   2. ⭐ R3.1: 主状态 + 独立"等审批"徽标 —— 两件事不互相吞。
 *      只留一个状态就必然丢掉一个真信息。
 *   3. ⭐ 失败 ≠ 全员空闲 / 未知 ≠ 空闲 —— 这两条是"降级把故障伪装成正常"
 *      的两个方向, 也是本仓库反复警告的那类错误。
 *   4. ⭐ 轮询竞态: 过期响应必须被丢弃(否则状态会"倒着跳回去")。
 *   5. ⭐ 抽屉竞态: 切换员工后, 先发的旧响应不得覆盖新选中。
 */

import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import OfficeDeskCard from '../src/components/OfficeDeskCard'
import VirtualOffice from '../src/components/VirtualOffice'
import { useOfficeStore } from '../src/stores/office'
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

/** 把 store 直接塞成给定状态(绕过网络) —— 用于**只渲染单卡**的场景 */
function seedStore(employees: OfficeEmployee[], extra: Partial<ReturnType<typeof useOfficeStore.getState>> = {}) {
  useOfficeStore.setState({
    employees,
    loading: false,
    error: null,
    degraded: false,
    lastUpdatedAt: null,
    selectedEmployeeId: null,
    detail: null,
    loadingDetail: false,
    detailError: null,
    ...extra,
  })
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
// 一、四态 → 视觉
// ============================================================

describe('工位卡的四态视觉', () => {
  it('执行中 → 品牌色扫动条 + 文案「执行中」', () => {
    const { container } = render(<OfficeDeskCard employee={emp({ work_state: 'running' })} onOpen={() => {}} />)
    expect(container.querySelector('.office-activity-scan')).toBeTruthy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('执行中')
  })

  it('⭐ 等审批 → 琥珀环脉冲, 且**不是**扫动条', () => {
    const { container } = render(
      <OfficeDeskCard employee={emp({ work_state: 'awaiting_approval' })} onOpen={() => {}} />,
    )
    expect(container.querySelector('.office-desk-pending')).toBeTruthy()
    expect(container.querySelector('.office-activity-scan')).toBeFalsy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('等审批')
  })

  it('排队待跑 → 静态灰点, **不得**有任何循环动画', () => {
    const { container } = render(
      <OfficeDeskCard employee={emp({ work_state: 'queued' })} onOpen={() => {}} />,
    )
    expect(container.querySelector('.office-activity-dot')).toBeTruthy()
    expect(container.querySelector('.office-activity-scan')).toBeFalsy()
    expect(container.querySelector('.office-desk-pending')).toBeFalsy()
  })

  it('空闲 → 没有任何活动条', () => {
    const { container } = render(
      <OfficeDeskCard employee={emp({ work_state: 'idle' })} onOpen={() => {}} />,
    )
    expect(container.querySelector('.office-activity-scan')).toBeFalsy()
    expect(container.querySelector('.office-activity-dot')).toBeFalsy()
    expect(container.querySelector('.office-desk-pending')).toBeFalsy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('空闲')
  })

  it('⭐ 未知状态 → 显示「状态未知」, **绝不**显示「空闲」', () => {
    const { container } = render(
      <OfficeDeskCard employee={emp({ work_state: 'unknown' })} onOpen={() => {}} />,
    )
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('状态未知')
    expect(screen.getByTestId('office-state-it_support').textContent).not.toBe('空闲')
    expect(container.querySelector('.office-activity-scan')).toBeFalsy()
  })

  it('work_state 缺失 → 也按「状态未知」处理(不猜)', () => {
    render(
      <OfficeDeskCard
        employee={emp({ work_state: undefined as unknown as OfficeEmployee['work_state'] })}
        onOpen={() => {}}
      />,
    )
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('状态未知')
  })

  it('work_state 的文案表覆盖全部取值(含 unknown)', () => {
    for (const key of ['running', 'awaiting_approval', 'queued', 'idle', 'unknown']) {
      expect(WORK_STATE_LABELS[key], `${key} 缺文案`).toBeTruthy()
    }
  })
})

// ============================================================
// 二、⭐ R3.1: 主状态 + 独立等审批徽标
// ============================================================

describe('⭐ 多任务时两件事不互相吞 (R3.1)', () => {
  it('主状态执行中 + 存在等审批任务 → 扫动条**和**琥珀徽标同时在', () => {
    render(
      <OfficeDeskCard
        employee={emp({ work_state: 'running', waiting_approval_count: 1 })}
        onOpen={() => {}}
      />,
    )
    expect(document.querySelector('.office-activity-scan')).toBeTruthy()
    expect(screen.getByTestId('office-pending-it_support')).toBeTruthy()
    expect(screen.getByTestId('office-pending-it_support').textContent).toContain('等审批 1')
  })

  it('主状态就是等审批 → **不重复**渲染徽标(活动条已经说清楚了)', () => {
    render(
      <OfficeDeskCard
        employee={emp({ work_state: 'awaiting_approval', waiting_approval_count: 1 })}
        onOpen={() => {}}
      />,
    )
    expect(screen.queryByTestId('office-pending-it_support')).toBeFalsy()
  })

  it('没有等审批任务 → 不渲染徽标', () => {
    render(<OfficeDeskCard employee={emp({ work_state: 'running', waiting_approval_count: 0 })} onOpen={() => {}} />)
    expect(screen.queryByTestId('office-pending-it_support')).toBeFalsy()
  })
})

// ============================================================
// 三、⭐ 失败 ≠ 全员空闲
// ============================================================

describe('⭐ 失败与未知都不是空闲', () => {
  it('概览失败 → 显式错误态, 且**不渲染**任何「空闲」工位卡', async () => {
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
})

// ============================================================
// 四、渲染与顺序
// ============================================================

describe('办公室页面', () => {
  it('⭐ 卡序按 API 给的顺序渲染, 前端**不**重排(工位是固定座位)', async () => {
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

  it('点击工位卡 → 回调该员工 id', () => {
    const onOpen = vi.fn()
    render(<OfficeDeskCard employee={emp({ employee_id: 'finance' })} onOpen={onOpen} />)
    fireEvent.click(screen.getByTestId('office-desk-finance'))
    expect(onOpen).toHaveBeenCalledWith('finance')
  })

  it('⭐ 键盘可达: Enter 与 Space 都能触发(与名册卡同款可达性)', () => {
    const onOpen = vi.fn()
    render(<OfficeDeskCard employee={emp({ employee_id: 'ops' })} onOpen={onOpen} />)
    const card = screen.getByTestId('office-desk-ops')
    expect(card.getAttribute('role')).toBe('button')
    expect(card.getAttribute('tabindex')).toBe('0')
    fireEvent.keyDown(card, { key: 'Enter' })
    fireEvent.keyDown(card, { key: ' ' })
    expect(onOpen).toHaveBeenCalledTimes(2)
    expect(onOpen).toHaveBeenCalledWith('ops')
  })
})

// ============================================================
// 五、⭐ 轮询与竞态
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
    const calls: number[] = []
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
    calls.push(1)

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
