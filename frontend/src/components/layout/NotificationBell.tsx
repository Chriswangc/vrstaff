/**
 * components/layout/NotificationBell.tsx — 顶栏通知铃铛
 *
 * 先接现有待审批数据；S6 接站内消息后仍在同一入口展示。
 * 徽标遵守「取不到 ≠ 0」：加载失败显示问号，不静默消失。
 */

import { useCallback, useEffect, useState } from 'react'
import { BellOutlined } from '@ant-design/icons'
import CountBadge, { UnknownCountBadge } from '../CountBadge'
import { useChatStore } from '../../stores/chat'
import { useDrawerStore } from '../../stores/drawer'
import {
  useWorkforceStore,
  pendingApprovalCount,
  pendingApprovalUnavailable,
} from '../../stores/workforce'
import { unreadNotificationCount } from '../../api/notifications'

export default function NotificationBell() {
  const isStreaming = useChatStore((s) => s.isStreaming)
  const drawerKind = useDrawerStore((s) => s.kind)
  const openDrawer = useDrawerStore((s) => s.open)
  const closeDrawer = useDrawerStore((s) => s.close)
  const loadApprovals = useWorkforceStore((s) => s.loadApprovals)
  const badgeCount = useWorkforceStore(pendingApprovalCount)
  const unavailable = useWorkforceStore(pendingApprovalUnavailable)
  const [unread, setUnread] = useState<number | null>(null)

  useEffect(() => {
    void loadApprovals()
  }, [loadApprovals])

  useEffect(() => {
    let alive = true
    const refresh = () => {
      void unreadNotificationCount()
        .then((result) => { if (alive) setUnread(result.unread) })
        .catch(() => { /* 站内消息不可用时保留旧值，不把取不到伪装成 0 */ })
    }
    refresh()
    const timer = window.setInterval(refresh, 30_000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])

  const open = drawerKind === 'notification'
  const toggle = useCallback(() => {
    if (open) {
      closeDrawer()
      return
    }
    void loadApprovals()
    openDrawer('notification')
  }, [open, loadApprovals, openDrawer, closeDrawer])

  const displayCount = unread ?? badgeCount
  const label = unread != null
    ? `通知，${unread} 条未读`
    : unavailable
    ? '通知，待审批数取不到'
    : badgeCount != null
      ? `通知，待审批 ${badgeCount}`
      : '通知'

  return (
    <button
      type="button"
      className="app-notification-bell"
      aria-label={label}
      title={label}
      aria-expanded={open}
      onClick={toggle}
      data-testid="notification-bell"
    >
      {unavailable ? (
        <UnknownCountBadge size="small" offset={[-2, 2]} title="待审批数取不到">
          <BellOutlined />
        </UnknownCountBadge>
      ) : (
        <CountBadge count={displayCount ?? 0} size="small" offset={[-2, 2]}>
          <BellOutlined />
        </CountBadge>
      )}
      {isStreaming && (
        <span className="app-notification-streaming" data-testid="notification-bell-streaming" />
      )}
    </button>
  )
}
