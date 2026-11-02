/**
 * ============================================================
 * chiefHome.test.tsx — 主管 · 首页 守卫 (2026-10-26 建立 / 2026-11-01 批次 8-Y 改判)
 * ============================================================
 *
 * 对应实现: components/ChiefHome.tsx / stores/navigation.ts(jumpToChatWithQuestion)
 *
 * 守的是**门面页的交互契约**:
 *
 *   1. 身份卡(hero)必须亮明主管身份 —— 主管不是员工, 欢迎语不能
 *      退回"企业知识助手"那套通用人设(与 chatEmptyState 守的是同一件事)。
 *   2. 「开始对话」→ chat 视图(不带问题)。
 *   3. 常见问题点击 → **一次原子跳转**: pendingView='chat' + pendingQuestion=
 *      问题文本 —— 少一半就是"切了视图但问题没带上"。
 *   4. 团队速览: 名册有谁就展示谁, 点击直达该员工工作台。
 *   5. 快捷入口 → 对应视图。
 *   6. consumeQuestion 取走即清空 —— 重挂载不会重发同一问。
 *
 * ⭐⭐⭐ 批次 8-Y 的**改判** (本文件原来有一条守卫把缺陷钉成了"正确行为"):
 *
 *   原文第 6 条纪律写的是「欢迎语缺失 → **本地兜底文案**, 仍然亮明主管身份」,
 *   对应用例还断言 hero 里有「主管」——
 *   ⇒ 它锁住了 ChiefHome 里那段硬编码兜底:
 *     title: '您好，我是主管'
 *     description: '团队的主管：把您的问题派给最合适的专业 Agent 或虚拟员工,
 *                   必要时发起咨询并综合作答。'
 *
 *   那段 description 与 D6 的 owner (stores/profile.ts) **直接冲突**:
 *     「失败语义（D6）: 取不到就**保持未加载态**, 不回退任何本地文案」
 *     api/profile.ts: 「本文件**不得**加任何兜底常量：取不到就是不显示（D6）」
 *     ChatWindow.tsx: 「刻意**不**给 title/description 兜底:
 *                      兜底值会在换域后继续说旧领域的话, 而接口 200 一切正常」
 *
 *   ⇒ 那段 description 还是一句**能力宣称**: profile 接口挂了的时候
 *     整条对话链路也不通, 页面却仍在宣称主管能派单/咨询/综合作答
 *     ⇒ 「界面不许许诺做不到的事」; 而且下面**能力条**已经列了同样三条
 *     ⇒ 它本来就是第二份重复宣称。
 *
 *   ⇒ 8-Y 的处置: **标题**的兜底收敛为**角色名**「主管」(不含领域内容,
 *     换域后依然成立 ⇒ 不是第二真相源; 先例: chatEmptyState 用
 *     employee.display_name 当标题), **description 不再兜底**。
 *     ⇒ 本文件原来那条守卫随之改写 —— 保留它的**意图**(仍亮明主管身份),
 *       换掉它的**机制**(本地领域话术兜底)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import ChiefHome from '../src/components/ChiefHome'
import { useNavigationStore } from '../src/stores/navigation'
import { useProfileStore } from '../src/stores/profile'
import { useWorkforceStore } from '../src/stores/workforce'
import { FETCH_NOTICE } from '../src/components/fetchState'
import type { EmployeeItem } from '../src/api/tasks'

/**
 * ⭐ 名册接口的替身。
 *
 * ⚠️ 为什么必须 mock: ChiefHome 挂载时**自己**会拉名册
 *   (`employees.length === 0` 的守卫) ⇒ 不 mock 的话, 真实请求在 jsdom 里必然失败
 *   ⇒ rosterError 会被**异步**写进去 ⇒ 断言「名册真的为空」会被这次失败打穿
 *   ⇒ 症状是"用例偶发红", 真因是"夹具在跟产品抢数据"。
 */
const mockListEmployees = vi.hoisted(() => vi.fn())

vi.mock('../src/api/tasks', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  listEmployees: mockListEmployees,
}))

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '财务专员',
    node: 'finance_employee',
    handoff_targets: ['it_support'],
    description: '报销/发票/结算/预算口径',
    avatar: 'finance',
    capabilities: [],
    duties: ['报销审核'],
    ...over,
  } as EmployeeItem
}

describe('主管 · 首页', () => {
  beforeEach(() => {
    useNavigationStore.setState({ pendingView: null, pendingQuestion: null })
    useProfileStore.setState({
      welcome: { title: '您好，我是主管', description: '团队的主管：派单、咨询、综合作答' },
      suggestions: [
        { key: 'q1', intent: 'business', label: '支付网关有哪些核心功能？' },
        { key: 'q2', intent: 'troubleshoot', label: 'VPN 连不上怎么排查？' },
      ],
      loaded: true,
    })
    // ⚠️ rosterError 必须一起复位: 否则上一条用例留下的失败会**串台**
    //   到下一条 (错误分域的纪律, 同 store 里另一个域的错误不许染到别的域)。
    useWorkforceStore.setState({
      employees: [employee()],
      loadingRoster: false,
      rosterError: null,
    })
    mockListEmployees.mockResolvedValue({ employees: [] })
  })

  it('hero 亮明主管身份, 不退回通用人设', () => {
    render(<ChiefHome />)
    const hero = screen.getByTestId('chief-hero')
    expect(hero.textContent).toContain('您好，我是主管')
    expect(hero.textContent).not.toContain('企业知识助手')
  })

  it('⭐⭐ 欢迎语缺失 → 仍然亮明主管身份, 但**不出现任何领域/能力话术**', () => {
    // ⭐⭐⭐ 8-Y 改判: 原来这条断言的是"有本地兜底文案"。
    //   现在守的是**效果**: 身份不塌陷 (标题仍是角色名),
    //   但**不许**出现本地写死的领域话术/能力宣称。
    useProfileStore.setState({ welcome: null, suggestions: [], loaded: false })
    render(<ChiefHome />)
    const hero = screen.getByTestId('chief-hero')
    expect(hero.textContent, '欢迎语取不到时主管身份塌陷了').toContain('主管')
    // ⭐ 关键: 这三段是**本地硬编码**的领域话术/能力宣称
    for (const lie of ['您好，我是主管', '团队的主管', '派单', '咨询', '综合作答']) {
      expect(
        hero.textContent,
        `欢迎语取不到时 hero 仍显示了本地兜底话术「${lie}」⇒ 违反 D6`,
      ).not.toContain(lie)
    }
  })

  it('⭐ 欢迎语正常时, 后端下发的文案原样显示 (不被本地覆盖)', () => {
    useProfileStore.setState({
      welcome: { title: '后端域主管', description: '后端下发的领域描述' },
      suggestions: [],
      loaded: true,
    })
    render(<ChiefHome />)
    const hero = screen.getByTestId('chief-hero')
    expect(hero.textContent).toContain('后端域主管')
    expect(hero.textContent).toContain('后端下发的领域描述')
  })

  it('「开始对话」→ chat 视图(不带问题)', () => {
    render(<ChiefHome />)
    fireEvent.click(screen.getByTestId('chief-start-chat'))
    const nav = useNavigationStore.getState()
    expect(nav.pendingView).toBe('chat')
    expect(nav.pendingQuestion).toBeNull()
  })

  it('⭐ 常见问题点击 = 一次原子跳转(视图 + 问题同时带上)', () => {
    render(<ChiefHome />)
    fireEvent.click(screen.getByTestId('chief-suggestion-q1'))
    const nav = useNavigationStore.getState()
    expect(nav.pendingView).toBe('chat')
    expect(nav.pendingQuestion).toBe('支付网关有哪些核心功能？')
  })

  it('建议词未加载 → 常见问题区整段不渲染(不摆空壳)', () => {
    useProfileStore.setState({ suggestions: [] })
    render(<ChiefHome />)
    expect(screen.queryByTestId('chief-suggestions-section')).toBeNull()
  })

  it('团队速览: 渲染名册成员, 点击直达工作台', () => {
    render(<ChiefHome />)
    const card = screen.getByTestId('chief-member-finance')
    expect(card.textContent).toContain('财务专员')
    fireEvent.click(card)
    const nav = useNavigationStore.getState()
    expect(nav.pendingView).toBe('workspace')
    expect(nav.pendingEmployeeId).toBe('finance')
  })

  it('快捷入口 → 对应视图', () => {
    render(<ChiefHome />)
    fireEvent.click(screen.getByTestId('chief-quicklink-tasks'))
    expect(useNavigationStore.getState().pendingView).toBe('tasks')
  })
})

// ============================================================
// 批次 8-Y: 「取不到」必须说成「取不到」(主管首页 · 团队速览)
// ============================================================

describe('主管 · 首页 · 团队速览的降级语义', () => {
  beforeEach(() => {
    useNavigationStore.setState({ pendingView: null, pendingQuestion: null })
    useProfileStore.setState({
      welcome: { title: '您好，我是主管', description: '团队的主管：派单、咨询、综合作答' },
      suggestions: [],
      loaded: true,
    })
    useWorkforceStore.setState({
      employees: [],
      loadingRoster: false,
      rosterError: null,
    })
    mockListEmployees.mockReset()
  })

  it('⭐⭐⭐ 名册取不到 ⇒ 说「取不到」, 不是「没有团队」', async () => {
    // ⭐⭐⭐ 失败要**从接口制造**, 不能直接往 store 塞 rosterError:
    //   组件挂载时**自己**会拉名册 (employees.length === 0 的守卫),
    //   一次成功的响应就会把 rosterError 清成 null ⇒ 直接塞的值会被覆盖
    //   ⇒ 症状是"断言偶发不成立", 真因是"夹具在跟产品抢数据"。
    mockListEmployees.mockRejectedValue(new Error('后端 500'))
    render(<ChiefHome />)

    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())
    const notice = screen.getByTestId('fetch-notice')
    expect(notice.getAttribute('data-phase')).toBe('error')
    // ⭐ 失败态的**统一**呈现 (见 components/fetchState.ts::FETCH_NOTICE)
    expect(screen.getByText(FETCH_NOTICE.error.title)).toBeTruthy()
    expect(screen.getByText(FETCH_NOTICE.error.hint)).toBeTruthy()
    expect(screen.getByTestId('fetch-notice-detail').textContent).toBe('后端 500')
  })

  it('⭐⭐⭐ 名册取不到 ⇒ 团队区**不许**渲染成员卡 (那会让人以为团队是空的)', async () => {
    mockListEmployees.mockRejectedValue(new Error('后端 500'))
    render(<ChiefHome />)

    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())
    expect(screen.queryByTestId('chief-member-finance')).toBeNull()
    // ⭐ 也不许落回"什么都没有"的静默: 那一节必须在, 而且必须**说出来**
    expect(screen.queryByTestId('chief-team-section')).not.toBeNull()
  })

  it('⭐⭐ 名册取不到 ⇒ 有重试, 点它真的重新拉名册', async () => {
    mockListEmployees.mockRejectedValue(new Error('后端 500'))
    render(<ChiefHome />)
    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())

    // ⭐ antd 会给**双汉字**按钮插空格(仓库已知坑) ⇒ 用正则匹配
    const retry = screen.getByText(/重\s*试/)
    // 挂载时组件自己拉过一次 ⇒ 先记下基数
    const before = mockListEmployees.mock.calls.length
    fireEvent.click(retry)
    expect(
      mockListEmployees.mock.calls.length,
      '点了重试却没有重新拉名册 ⇒ 用户只能干等',
    ).toBeGreaterThan(before)
  })

  it('⭐⭐ 名册真的为空 ⇒ 团队区不渲染 (真的没有 ⇒ 没有团队可看, 不是谎)', async () => {
    mockListEmployees.mockResolvedValue({ employees: [] })
    render(<ChiefHome />)
    // 等这次拉取落地 (否则断言的是"还没拉完"的中间态)
    await waitFor(() => expect(mockListEmployees).toHaveBeenCalled())
    await waitFor(() => expect(useWorkforceStore.getState().loadingRoster).toBe(false))

    expect(screen.queryByTestId('chief-team-section')).toBeNull()
    expect(screen.queryByTestId('fetch-notice')).toBeNull()
  })

  it('⭐ 名册正常 ⇒ 团队区渲染成员, 且**不挂**失败提示', () => {
    useWorkforceStore.setState({ employees: [employee()], rosterError: null })
    render(<ChiefHome />)
    expect(screen.getByTestId('chief-team-section')).toBeTruthy()
    expect(screen.getByTestId('chief-member-finance')).toBeTruthy()
    expect(screen.queryByTestId('fetch-notice')).toBeNull()
  })
})

describe('consumeQuestion 的取走即清空纪律', () => {
  it('取走一次后 store 已清空 —— 重挂载不会重发同一问', () => {
    useNavigationStore.setState({ pendingView: null, pendingQuestion: 'VPN 连不上？' })
    const first = useNavigationStore.getState().consumeQuestion()
    expect(first).toBe('VPN 连不上？')
    expect(useNavigationStore.getState().consumeQuestion()).toBeNull()
  })

  it('空态取走返回 null 而不是空串', () => {
    useNavigationStore.setState({ pendingQuestion: null })
    expect(useNavigationStore.getState().consumeQuestion()).toBeNull()
  })
})
