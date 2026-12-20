/**
 * components/layout/NotificationBell.tsx — 顶栏通知铃铛
 *
 * 先接现有待审批数据；S6 接站内消息后仍在同一入口展示。
 * 徽标遵守「取不到 ≠ 0」：加载失败显示问号，不静默消失。
 */

import { useCallback, useEffect } from 'react'
import { BellOutlined } from '@ant-design/icons'
import CountBadge, { UnknownCountBadge } from '../CountBadge'
import { useChatStore } from '../../stores/chat'
import { useDrawerStore } from '../../stores/drawer'
import {
  useWorkforceStore,
  pendingApprovalCount,
  pendingApprovalUnavailable,
} from '../../stores/workforce'

export default function NotificationBell() {
  const isStreaming = useChatStore((s) => s.isStreaming)
  const drawerKind = useDrawerStore((s) => s.kind)
  const openDrawer = useDrawerStore((s) => s.open)
  const closeDrawer = useDrawerStore((s) => s.close)
  const loadApprovals = useWorkforceStore((s) => s.loadApprovals)
  const badgeCount = useWorkforceStore(pendingApprovalCount)
  const unavailable = useWorkforceStore(pendingApprovalUnavailable)

  useEffect(() => {
    void loadApprovals()
  }, [loadApprovals])

  const open = drawerKind === 'notification'
  const toggle = useCallback(() => {
    if (open) {
      closeDrawer()
      return
    }
    void loadApprovals()
    openDrawer('notification')
  }, [open, loadApprovals, openDrawer, closeDrawer])

  const label = unavailable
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
        <CountBadge count={badgeCount ?? 0} size="small" offset={[-2, 2]}>
          <BellOutlined />
        </CountBadge>
      )}
      {isStreaming && (
        <span className="app-notification-streaming" data-testid="notification-bell-streaming" />
      )}
    </button>
  )
}
