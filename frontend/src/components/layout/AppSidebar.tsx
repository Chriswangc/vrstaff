/**
 * components/layout/AppSidebar.tsx — 主导航侧栏
 *
 * 桌面端是 232 / 64 的 Sider；窄屏改为左侧 Drawer，选中条目后由调用方关闭。
 */

import { Drawer, Layout } from 'antd'
import { SIDER_COLLAPSED, SIDER_WIDTH, VIEWS, viewTitle, type View } from '../../views'
import { visibleNavigation } from '../../config/navigation'

const { Sider } = Layout

interface Props {
  currentView: View | null
  permissions: string[] | undefined
  collapsed: boolean
  narrow: boolean
  mobileOpen: boolean
  onNavigate: (view: View) => void
  onMobileClose: () => void
}

function SidebarContent({
  currentView,
  permissions,
  collapsed,
  onNavigate,
}: Pick<Props, 'currentView' | 'permissions' | 'collapsed' | 'onNavigate'>) {
  const groups = visibleNavigation(permissions)
  return (
    <nav className="app-sidebar-nav" aria-label="主导航" data-testid="app-sidebar">
      {groups.map((group) => (
        <section className="app-sidebar-group" key={group.id} data-testid={`nav-group-${group.id}`}>
          {!collapsed && group.label && (
            <h2 className="app-sidebar-group-title">{group.label}</h2>
          )}
          {group.items.map((item) => {
            const Icon = VIEWS[item.view].icon
            const active = currentView === item.view
            return (
              <button
                key={item.view}
                type="button"
                className={`app-sidebar-item${active ? ' app-sidebar-item-active' : ''}`}
                aria-current={active ? 'page' : undefined}
                aria-label={item.label}
                title={viewTitle(item.view)}
                onClick={() => onNavigate(item.view)}
                data-testid={`nav-${item.view}`}
              >
                <span className="app-sidebar-item-icon">
                  <Icon />
                </span>
                {!collapsed && <span className="app-sidebar-item-label">{item.label}</span>}
              </button>
            )
          })}
        </section>
      ))}
    </nav>
  )
}

export default function AppSidebar({
  currentView,
  permissions,
  collapsed,
  narrow,
  mobileOpen,
  onNavigate,
  onMobileClose,
}: Props) {
  if (narrow) {
    return (
      <Drawer
        open={mobileOpen}
        placement="left"
        width={SIDER_WIDTH}
        closable={false}
        onClose={onMobileClose}
        className="app-sidebar-mobile"
      >
        <SidebarContent
          currentView={currentView}
          permissions={permissions}
          collapsed={false}
          onNavigate={onNavigate}
        />
      </Drawer>
    )
  }

  return (
    <Sider
      width={SIDER_WIDTH}
      collapsedWidth={SIDER_COLLAPSED}
      collapsed={collapsed}
      collapsible
      trigger={null}
      className="app-sidebar"
    >
      <SidebarContent
        currentView={currentView}
        permissions={permissions}
        collapsed={collapsed}
        onNavigate={onNavigate}
      />
    </Sider>
  )
}
