/**
 * notificationBell.test.tsx — 顶栏通知铃铛守卫
 *
 * 覆盖父级批准数、点击开通知抽屉且不跳 URL、未知数与流式状态。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

const mockApi = vi.hoisted(() => ({
  listApprovals: vi.fn(),
}))
vi.mock('../src/api/tasks', () => mockApi)

import NotificationBell from '../src/components/layout/NotificationBell'
import { ApiError } from '../src/api/client'
import { useWorkforceStore } from '../src/stores/workforce'
import { useDrawerStore } from '../src/stores/drawer'
import { useChatStore } from '../src/stores/chat'
import { badgeText } from './helpers/countBadge'

beforeEach(() => {
  vi.clearAllMocks()
  useDrawerStore.setState({ kind: null, payload: {} })
  useChatStore.setState({ isStreaming: false })
  useWorkforceStore.setState({
    approvals: [],
    approvalsTotal: 0,
    approvalsScope: null,
    loadingApprovals: false,
    approvalsForbidden: false,
    approvalsLoadError: null,
  })
})

afterEach(() => {
  cleanup()
})

describe('NotificationBell', () => {
  it('挂载即读取待审批总数，徽标照实显示 137（不封顶成 99+）', async () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 137 })
    render(<NotificationBell />)
    const bell = screen.getByTestId('notification-bell')
    await waitFor(() => expect(badgeText(bell)).toBe('137'))
    expect(mockApi.listApprovals).toHaveBeenCalled()
    expect(bell.getAttribute('aria-label')).toContain('待审批 137')
  })

  it('点击铃铛打开通知抽屉，不改变页面 URL', () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
    const before = window.location.href
    render(<NotificationBell />)
    fireEvent.click(screen.getByTestId('notification-bell'))
    expect(useDrawerStore.getState().kind).toBe('notification')
    expect(window.location.href).toBe(before)
    fireEvent.click(screen.getByTestId('notification-bell'))
    expect(useDrawerStore.getState().kind).toBeNull()
  })

  it('审批数取不到时显示问号，不退化成“没有待办”', async () => {
    mockApi.listApprovals.mockRejectedValue(new ApiError('boom', 500))
    render(<NotificationBell />)
    await waitFor(() => expect(screen.getByTestId('unknown-count-badge')).toBeTruthy())
    expect(badgeText(screen.getByTestId('notification-bell'))).toBe('?')
    expect(screen.getByTestId('notification-bell').getAttribute('aria-label')).toContain('取不到')
  })

  it('正在生成回答时带流式小点', () => {
    mockApi.listApprovals.mockResolvedValue({ approvals: [], total: 0 })
    useChatStore.setState({ isStreaming: true })
    render(<NotificationBell />)
    expect(screen.getByTestId('notification-bell-streaming')).toBeTruthy()
  })
})
