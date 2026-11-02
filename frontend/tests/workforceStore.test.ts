/**
 * ============================================================
 * workforceStore.test.ts — 名册 store 的请求去重守卫
 * ============================================================
 *
 * 守的性质 (2026-10-29 浏览器级回归实测缺陷):
 *   名册有**多个**挂载点会在同一帧调 loadRoster:
 *     ModuleRail(左栏, 全局常驻) / EmployeesRoster(员工名册画布) /
 *     ChiefHome(主管首页) / EmployeeWorkspace(工作台) / WorkforceView(任务台)
 *   它们的守卫都是 `employees.length === 0` —— 而"取到之前"这个窗口里
 *   **所有**守卫同时为真 ⇒ 首屏并发打出 N 个**一模一样的** GET /api/employees。
 *   实测 (Playwright 真浏览器): 首屏 2 次, 相隔 3ms。
 *
 * ⭐ 为什么这条不变量住在 **store** 而不是每个组件里:
 *   "同一时刻只该有一次名册请求在飞" 是这个 store 的不变量。
 *   在每个组件里加锁 = 把同一个不变量抄 N 份, 下次加第五个调用点就漏了。
 *
 * ⭐ 为什么是"在飞去重"而不是"有数据就跳过":
 *   ModuleRail 每 30s 轮询一次, 目的是**刷新**状态灯(谁在忙)。
 *   "有数据就不请求"会让状态永远停在首屏那一帧 ⇒ 那是错的。
 *   ⇒ 只合并**并发**请求, 顺序请求照发。
 *
 * ⚠️ 为什么用**可控的 deferred** 而不是"永不 resolve"的假实现:
 *   loadRoster 会 await 请求, 永不 resolve ⇒ 测试自己卡到超时。
 *   ⇒ 造一个"由测试自己决定何时 resolve"的 promise, 才能稳定地
 *   **把并发窗口撑开**并断言请求次数。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { useWorkforceStore } from '../src/stores/workforce'
import * as tasksApi from '../src/api/tasks'
// ⭐ 8-J 类型检查: 名册夹具必须按**接口类型**标注 ——
//   否则对象字面量里的 `status: 'idle'` 会被拓宽成 `string`,
//   而 `EmployeeItem.status` 是 `'busy' | 'idle'` ⇒ mock 与真实契约悄悄对不上。
import type { EmployeeItem } from '../src/api/tasks'

interface Deferred<T> {
  promise: Promise<T>
  resolve: (v: T) => void
  reject: (e: unknown) => void
}

/** 可控的 deferred: 测试自己决定请求何时落地。 */
function deferred<T>(): Deferred<T> {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const ROSTER: { employees: EmployeeItem[] } = {
  employees: [
    {
      employee_id: 'finance',
      display_name: '财务专员',
      title: '财务专员',
      node: 'finance_employee',
      handoff_targets: [],
      description: '报销/发票/结算',
      avatar: 'finance',
      capabilities: [],
      duties: ['报销审核'],
      stats: { active: 0, done_7d: 0, failed_7d: 0 },
      status: 'idle',
    },
  ],
}

beforeEach(() => {
  useWorkforceStore.setState({
    employees: [],
    loadingRoster: false,
    // ⭐ 批次 8-T: 错误分域 (rosterError / tasksError / actionError)。
    rosterError: null,
    tasksError: null,
    actionError: null,
  })
  vi.restoreAllMocks()
})

describe('⭐ 名册请求的并发去重', () => {
  it('⭐ 并发调 loadRoster 只打**一次**请求 (多个挂载点同帧触发)', async () => {
    const gate = deferred<typeof ROSTER>()
    const spy = vi.spyOn(tasksApi, 'listEmployees').mockReturnValue(gate.promise)

    // 模拟首屏: 工位栏 + 总览页 + 主管首页同帧各调一次
    const calls = [
      useWorkforceStore.getState().loadRoster(),
      useWorkforceStore.getState().loadRoster(),
      useWorkforceStore.getState().loadRoster(),
    ]

    // ⭐ 在请求还没落地时就断言 —— 这才是"并发窗口"里的次数
    expect(
      spy.mock.calls.length,
      `并发调了 3 次 loadRoster, 却打了 ${spy.mock.calls.length} 次请求 —— 在飞去重没生效`,
    ).toBe(1)

    gate.resolve(ROSTER)
    await Promise.all(calls)
    expect(useWorkforceStore.getState().employees).toHaveLength(1)
  })

  it('⭐ 顺序调用**照发** (30s 轮询要真的刷新, 不能被去重吃掉)', async () => {
    const spy = vi.spyOn(tasksApi, 'listEmployees').mockResolvedValue(ROSTER as never)

    await useWorkforceStore.getState().loadRoster()
    await useWorkforceStore.getState().loadRoster()

    expect(
      spy.mock.calls.length,
      '顺序调了两次却只打了一次请求 ⇒ 轮询刷新被去重误伤',
    ).toBe(2)
  })

  it('⭐ 请求失败后不吞掉下一次 (错误态不能让 store 卡在"在飞")', async () => {
    vi.spyOn(tasksApi, 'listEmployees').mockRejectedValueOnce(new Error('boom'))

    await useWorkforceStore.getState().loadRoster()
    // ⭐ 批次 8-T: 错误**分域** —— 名册的失败落在 rosterError 上
    //   (以前是一个共用的 `error`, 名册失败会把任务台也染成"取不到")。
    expect(useWorkforceStore.getState().rosterError).toBe('boom')
    expect(useWorkforceStore.getState().loadingRoster).toBe(false)

    // 失败之后必须还能再发一次 —— 否则一次抖动就让名册永远空着
    const spy = vi.spyOn(tasksApi, 'listEmployees').mockResolvedValue(ROSTER as never)
    await useWorkforceStore.getState().loadRoster()
    expect(spy.mock.calls.length, '失败后没能再发一次请求 ⇒ 名册永久卡死').toBe(1)
    expect(useWorkforceStore.getState().employees).toHaveLength(1)
  })

  it('⭐ 并发调用**共享同一次结果** (后来的调用者拿到的是同一份数据)', async () => {
    const gate = deferred<typeof ROSTER>()
    const spy = vi.spyOn(tasksApi, 'listEmployees').mockReturnValue(gate.promise)

    const calls = [
      useWorkforceStore.getState().loadRoster(),
      useWorkforceStore.getState().loadRoster(),
    ]
    gate.resolve(ROSTER)
    await Promise.all(calls)

    expect(spy.mock.calls.length).toBe(1)
    expect(useWorkforceStore.getState().employees).toHaveLength(1)
    expect(useWorkforceStore.getState().employees[0].employee_id).toBe('finance')
  })

  it('⭐ 在飞期间 loadingRoster 为 true (骨架屏/转圈照常)', async () => {
    const gate = deferred<typeof ROSTER>()
    vi.spyOn(tasksApi, 'listEmployees').mockReturnValue(gate.promise)

    const p = useWorkforceStore.getState().loadRoster()
    expect(useWorkforceStore.getState().loadingRoster).toBe(true)

    gate.resolve(ROSTER)
    await p
    expect(useWorkforceStore.getState().loadingRoster).toBe(false)
  })
})
