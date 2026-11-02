/**
 * ============================================================
 * appDrawer.test.tsx — 全局抽屉守卫 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ⭐⭐ 这份守卫是**浏览器级回归抓出来的缺陷**的补票:
 *
 *   缺陷 (2026-10-29 浏览器级实测): 点办公室工位 → 右抽屉打开了,
 *   但抽屉里**只有「员工详情」四个字** —— 员工姓名、状态、动作流水全都不在。
 *
 *   根因: AppDrawer 渲染了 `<Drawer>`, 而 OfficeEmployeeDrawer **自己又渲染了一个
 *   `<Drawer>`** ⇒ 嵌套抽屉。内层通过 portal 挂到 body, 不在外层的内容区里
 *   ⇒ 外层看起来是空的, 用户点到的也是内层。
 *
 *   ⭐⭐ 为什么单测抓不到 (而这个缺陷确实溜过了单测):
 *   改写前的守卫只断言"抽屉 store 的 kind 变成了 employee" ——
 *   那是**机制**, 不是**效果**。机制正常而效果全错时, 它必然全绿。
 *   ⇒ 本守卫断言的是**效果**: 员工姓名必须出现在抽屉的内容里,
 *     且**全页面只有一个抽屉**。
 *
 * ⭐ 第二条守的性质: 抽屉是**非模态**的 (mask={false})。
 *   antd Drawer 默认带全屏遮罩, 它会拦掉左栏点击 ⇒
 *   "打开抽屉 → 想切模块"这条路被堵死。而本轮 IA 的全部意义就是让切换变便宜,
 *   一个遮罩就能把它堵回去。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import AppDrawer from '../src/components/AppDrawer'
import { useDrawerStore } from '../src/stores/drawer'
import { useOfficeStore } from '../src/stores/office'
import { useNavigationStore } from '../src/stores/navigation'
import type { OfficeEmployeeDetail } from '../src/api/office'

function detail(overrides: Partial<OfficeEmployeeDetail> = {}): OfficeEmployeeDetail {
  // ⭐ 用 satisfies 而不是 as: 少一个字段会被**编译期**抓住, 而不是等到
  //   渲染时炸。8-T 实测: 夹具漏了 active_tasks, 而抽屉正文要读它 ——
  //   ⇒ TypeError ⇒ 抽屉正文整块白掉, 4 条用例一起红(且红因与用例名无关,
  //   看起来像"抽屉坏了")。
  const base = {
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
  return { ...base, ...overrides }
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
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('⭐ 员工详情抽屉: 内容必须真的在抽屉里', () => {
  it('⭐⭐ 抽屉里能看到这位员工的名字与岗位 (不是只有一个空标题)', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(detail())

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    // ⭐ 抽屉外壳
    const drawer = screen.getByTestId('app-drawer-employee')
    expect(drawer).toBeTruthy()
    // ⭐⭐ 内容: 姓名与岗位必须出现在**抽屉里面**。
    //   ⚠️ 用 within(drawer) 而不是 screen.getByText —— 内层抽屉(嵌套缺陷)
    //   通过 portal 挂到 body, screen 也能找到它, 但它**不在抽屉里**。
    //   只有 within 才能把"内容真的在这个抽屉里"这条性质钉住。
    await waitFor(() => {
      expect(within(drawer).getByText('财务专员')).toBeTruthy()
    })
    expect(within(drawer).getByText('结算专员')).toBeTruthy()
  })

  it('⭐⭐ 全页面只有**一个**抽屉 (嵌套抽屉会让外层看起来是空的)', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(detail())

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    const { container } = render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText('财务专员')).toBeTruthy()
    })

    // antd 的抽屉根节点带 .ant-drawer —— 嵌套时会是两个
    const drawers = document.querySelectorAll('.ant-drawer')
    expect(drawers.length, `页面上有 ${drawers.length} 个抽屉 ⇒ 嵌套了`).toBe(1)
  })

  it('详情取不到 → 显式错误 + 重试(不是空列表)', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockRejectedValue(new Error('boom'))

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText(/取不到这位员工的详情/)).toBeTruthy()
    })
  })
})

describe('⭐ 抽屉是非模态的 (遮罩不许挡住左栏)', () => {
  it('⭐ 没有全屏遮罩 —— 否则开着抽屉就切不了模块', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(detail())

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    const { container } = render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText('财务专员')).toBeTruthy()
    })

    // antd 在 mask=true 时渲染 .ant-drawer-mask; 关掉遮罩后不应再有它
    expect(
      document.querySelectorAll('.ant-drawer-mask').length,
      '抽屉还在渲染全屏遮罩 ⇒ 左栏被挡住, 切模块的路被堵死',
    ).toBe(0)
  })
})

describe('抽屉状态唯一真相源', () => {
  it('⭐ 没有抽屉时**整个页面上**没有抽屉(断言改强: 8-W)', () => {
    useDrawerStore.setState({ kind: null, payload: {} })
    render(<AppDrawer />)

    // ⚠️⚠️ 旧写法是 `container.querySelector('.ant-drawer')` —— 那是**空判据**:
    //   antd 的抽屉走 **portal**(挂在 document.body 上) ⇒ container 里**永远**
    //   查不到 `.ant-drawer` ⇒ 那条断言**恒绿**, 抽屉挂在页面上也照样绿。
    //   ⇒ 8-W 改成查**整个 document** + 查抽屉的 testid 前缀。
    //   (正向对照在上面的「全页面只有**一个**抽屉」: 同一个选择器在抽屉
    //    打开时数得出 1 ⇒ 下面这两条不是恒绿。)
    expect(
      document.querySelectorAll('.ant-drawer').length,
      '抽屉关闭后仍挂在页面上 ⇒ 关闭不是"关闭"',
    ).toBe(0)
    expect(
      document.querySelectorAll('[data-testid^="app-drawer-"]').length,
      '抽屉关闭后它的 testid 还挂在页面上 ⇒ 关闭不是"关闭"',
    ).toBe(0)
  })

  it('⭐ 「进入工作台」跳转时抽屉让位(否则工作台被抽屉盖住)', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'getOfficeEmployee').mockResolvedValue(detail())

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByText('财务专员')).toBeTruthy()
    })

    // 模拟"进入工作台"的跳转请求
    useNavigationStore.setState({ pendingView: 'workspace', pendingEmployeeId: 'finance' })

    await waitFor(() => {
      expect(useDrawerStore.getState().kind).toBeNull()
    })
  })
})
