/**
 * messageDock.test.tsx — 右下角通知入口守卫 (2026-10-29 双模块 IA 重塑)
 *
 * ⭐⭐ 本文件守的是**语义变更**, 不只是存在性:
 *   上一轮 MessageDock 是"聚合面板 + 三个跳转入口"(点一下就换画布)。
 *   本轮用户选了「详情走右抽屉」而**没有**选「取消悬浮入口」⇒
 *   浮层保留, 但职责从"替你做跳转决定"变成"告诉你有东西等着"。
 *
 *   守的性质:
 *   1. FAB 常驻, 点击 → 打开**通知抽屉**(drawer store 的 kind='notification');
 *   2. ⭐ 点击通知**不发生任何画布跳转** (pendingView 保持 null) ——
 *      这是本轮最容易被做错的一条, 必须钉住;
 *   3. 待审批角标数 = workforce.approvals 里 status='pending' 的条数
 *      (真实数据, 不是装饰性数字);
 *   4. 生成中指示跟随 chat store 的 isStreaming;
 *   5. 抽屉开着时 FAB 退场 (抽屉本身就是展开态, 再留个浮图标会压在抽屉上)。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import MessageDock from '../src/components/MessageDock'
import { useWorkforceStore } from '../src/stores/workforce'
import { useNavigationStore } from '../src/stores/navigation'
import { useChatStore } from '../src/stores/chat'
import { useDrawerStore } from '../src/stores/drawer'
import { badgeText } from './helpers/countBadge'
import type { ApprovalItem } from '../src/api/tasks'

function approval(over: Partial<ApprovalItem> = {}): ApprovalItem {
  return {
    id: 1,
    task_id: 'task-1',
    action_id: 1,
    requested_by: 'it_support',
    status: 'pending',
    decided_by: null,
    decision_note: null,
    decided_at: null,
    expires_at: null,
    ...over,
  } as ApprovalItem
}

describe('MessageDock', () => {
  beforeEach(() => {
    useNavigationStore.setState({ pendingView: null })
    // ⭐ 8-P: 角标数带**口径**(approvalsScope) —— 口径不是 pending 就不显示。
    //   ⇒ 夹具必须把口径**一起**复位: 否则上一条用例留下的口径会漏进下一条,
    //   而 approvalsTotal 原来也没复位(它一直靠每条用例自己写全)。
    // ⭐⭐⭐ 8-AA: **失败标志也必须复位** ——
    //   上一条用例点过 FAB ⇒ MessageDock.toggle 会真的去拉审批端点
    //   ⇒ jsdom 里没有后端 ⇒ 请求失败 ⇒ store 记下 approvalsLoadError
    //   ⇒ 下一条用例的角标**莫名其妙变成问号**(「取不到」)。
    //   ⇒ 这不是产品坏了, 是**夹具没复位** ⇒ 状态漏进了下一条用例。
    useWorkforceStore.setState({
      approvals: [],
      employees: [],
      approvalsTotal: 0,
      approvalsScope: null,
      approvalsForbidden: false,
      approvalsLoadError: null,
    })
    useChatStore.setState({ isStreaming: false })
    useDrawerStore.setState({ kind: null, payload: {} })
  })

  it('FAB 常驻', () => {
    render(<MessageDock />)
    expect(screen.getByTestId('message-dock-fab')).toBeTruthy()
  })

  it('⭐ 点击 FAB → 打开通知抽屉 (kind=notification)', () => {
    render(<MessageDock />)
    fireEvent.click(screen.getByTestId('message-dock-fab'))
    expect(useDrawerStore.getState().kind).toBe('notification')
  })

  it('⭐⭐ 点击通知**不发生任何画布跳转** (本轮的核心语义)', () => {
    render(<MessageDock />)
    fireEvent.click(screen.getByTestId('message-dock-fab'))
    // 画布请求仍然是 null —— 通知不替你导航
    expect(useNavigationStore.getState().pendingView).toBeNull()
  })

  it('⭐ 待审批角标 = 后端给的**总数**, 不是已加载行的条数 (8-L)', () => {
    // ⭐⭐ 这条守的是 8-L 的核心性质:
    //   角标必须读 store.approvalsTotal (后端按同一 status 过滤算的总数),
    //   **不是** approvals.length (已加载那一页的条数)。
    //   旧写法数已加载行 ⇒ 待办超过 limit(50) 时角标永久封顶,
    //   用户以为只剩 50 个, 剩下的永远不被处理。
    useWorkforceStore.setState({
      approvals: [approval({ id: 1 }), approval({ id: 3 })],
      // 已加载 2 行, 但真实待办 137 条 ⇒ 角标必须显示 137
      approvalsTotal: 137,
      // ⭐ 8-P: 必须同时声明**口径** —— 这个数是「pending 集合」的总数。
      //   口径不是 pending 时界面**不显示**它(那是另一个集合的数)。
      approvalsScope: { status: 'pending' },
    })
    render(<MessageDock />)
    // ⭐ 读徽标的整段文字: antd 把多位数按位拆进多个 span,
    //   getByText('137') 匹配不到 (见 tests/helpers/countBadge.ts)。
    expect(badgeText(screen.getByTestId('message-dock-fab'))).toBe('137')
  })

  it('⭐⭐ 角标**不许封顶** (antd 默认 overflowCount=99 会把 137 渲染成 99+)', () => {
    // ⭐ 这条是 8-L 的**产品级**修法守卫:
    //   后端把精确总数送到前端了, 渲染层再把它压成 "99+" 等于白送 ——
    //   界面从此分不清"99 条待批"和"137 条待批"。
    //   ⇒ 计数徽标必须走 CountBadge(overflowCount 拉满)。
    useWorkforceStore.setState({
      approvals: [approval({ id: 1 })],
      approvalsTotal: 137,
      // ⭐ 8-P: 口径同上 —— 不声明口径, 角标就不显示(那才是对的: 口径未知)
      approvalsScope: { status: 'pending' },
    })
    render(<MessageDock />)
    const text = badgeText(screen.getByTestId('message-dock-fab'))
    expect(text).toBe('137')
    expect(text).not.toContain('99+')
  })

  it('待审批总数为 0 时不显示角标数字 (与旧行为一致)', () => {
    useWorkforceStore.setState({ approvals: [], approvalsTotal: 0 })
    render(<MessageDock />)
    // Badge count=0 ⇒ antd 不渲染数字
    expect(badgeText(screen.getByTestId('message-dock-fab'))).toBe('')
    expect(screen.queryByText('0')).toBeNull()
  })

  it('生成中指示跟随 chat store 的 isStreaming', () => {
    useChatStore.setState({ isStreaming: true })
    render(<MessageDock />)
    expect(screen.getByTestId('msgdock-streaming')).toBeTruthy()
  })

  it('抽屉开着时 FAB 退场 (抽屉本身就是展开态)', () => {
    useDrawerStore.setState({ kind: 'notification' })
    render(<MessageDock />)
    expect(screen.queryByTestId('message-dock-fab')).toBeNull()
  })
})
