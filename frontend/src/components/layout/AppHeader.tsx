/**
 * components/layout/AppHeader.tsx — 应用顶栏
 *
 * 顶栏只承担全局动作：折叠/唤出导航、当前页面标题、通知铃铛与用户菜单。
 */

import { MenuFoldOutlined, MenuUnfoldOutlined, MenuOutlined } from '@ant-design/icons'
import NotificationBell from './NotificationBell'
import UserMenu from './UserMenu'

interface Props {
  title: string
  collapsed: boolean
  narrow: boolean
  mobileOpen: boolean
  onToggleSidebar: () => void
}

export default function AppHeader({
  title,
  collapsed,
  narrow,
  mobileOpen,
  onToggleSidebar,
}: Props) {
  const label = narrow
    ? mobileOpen
      ? '关闭导航菜单'
      : '打开导航菜单'
    : collapsed
      ? '展开侧栏'
      : '折叠侧栏'

  return (
    <div className="app-header" data-testid="app-header">
      <button
        type="button"
        className="app-header-toggle"
        aria-label={label}
        aria-expanded={narrow ? mobileOpen : !collapsed}
        onClick={onToggleSidebar}
        data-testid="sidebar-toggle"
      >
        {narrow ? <MenuOutlined /> : collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
      </button>
      <h1 className="app-header-title" data-testid="app-header-title">
        {title}
      </h1>
      <div className="app-header-actions">
        <NotificationBell />
        <span className="app-header-separator" aria-hidden="true" />
        <UserMenu />
      </div>
    </div>
  )
}
