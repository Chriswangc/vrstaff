/**
 * ============================================================
 * 跨视图跳转通道: 员工跳转 (前端重构 P1)
 * ============================================================
 *
 * ⭐ 高亮定位的**两段式**是这套通道的核心设计, 这里逐条守住:
 *   App 收到请求后先 setView('workspace'), 而 EmployeeWorkspace 是
 *   **下一帧**才挂载的 —— 所以不能直接调它的方法, 只能把"要看哪个员工"
 *   存成 pending 状态, 由它挂载时自己消费。
 *   与既有的 pendingDocId 是同一个模式, 不是新发明。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { useNavigationStore } from '../src/stores/navigation'

beforeEach(() => {
  const nav = useNavigationStore.getState()
  nav.consumeView()
  nav.consumeEmployee()
  nav.consumePendingDoc()
})

describe('跳转到员工工作台', () => {
  it('jumpToEmployee 一次写全两半(视图 + 员工)', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToEmployee('hr_assistant')
    const s = useNavigationStore.getState()
    expect(s.pendingView).toBe('workspace')
    expect(s.pendingEmployeeId).toBe('hr_assistant')
  })

  it('consumeEmployee 取走即清空(否则离开再回来会重复跳转)', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToEmployee('finance')
    expect(nav.consumeEmployee()).toBe('finance')
    expect(useNavigationStore.getState().pendingEmployeeId).toBeNull()
    expect(nav.consumeEmployee()).toBeNull()
  })

  it('consumeView 不影响员工 id —— 两个字段各自独立, 互不吞', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToEmployee('ops')
    nav.consumeView()
    expect(useNavigationStore.getState().pendingView).toBeNull()
    expect(
      useNavigationStore.getState().pendingEmployeeId,
      'consumeView 不该顺手清掉员工 id —— App 分两步消费, 清早了员工就丢了',
    ).toBe('ops')
  })

  it('consumeEmployee 不影响视图请求', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToEmployee('sales')
    nav.consumeEmployee()
    expect(useNavigationStore.getState().pendingView).toBe('workspace')
  })
})

describe('跳转通道互不干扰', () => {
  it('员工跳转不影响文档高亮通道', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToDocument('doc-42', 'docs', true)
    nav.jumpToEmployee('it_support')
    // jumpToEmployee 只写自己那两个字段, 不该踩掉文档定位
    expect(useNavigationStore.getState().pendingDocId).toBe('doc-42')
    expect(useNavigationStore.getState().openPreviewAfterJump).toBe(true)
  })

  it('文档跳转不影响员工通道', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToEmployee('it_support')
    nav.jumpToDocument('doc-7', 'docs')
    expect(useNavigationStore.getState().pendingEmployeeId).toBe('it_support')
  })

  it('纯视图跳转不写员工 id', () => {
    const nav = useNavigationStore.getState()
    nav.jumpToView('graph')
    expect(useNavigationStore.getState().pendingView).toBe('graph')
    expect(useNavigationStore.getState().pendingEmployeeId).toBeNull()
  })
})
