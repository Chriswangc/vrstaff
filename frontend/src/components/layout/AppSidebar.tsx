/**
 * components/layout/AppSidebar.tsx — 业务域侧栏与域内页面导航
 *
 * 侧栏只展示六个业务域；具体页面由当前域内的 AppContextNav 承载。
 */

import { Drawer, Layout } from 'antd'
import { BrandLockup } from '../BrandMark'
import { SIDER_COLLAPSED, SIDER_WIDTH, VIEWS, viewTitle, type View } from '../../views'
import {
  navigationDomainOf,
  visibleNavigationDomains,
  type NavigationDomain,
} from '../../config/navigation'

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
  const domains = visibleNavigationDomains(permissions)
  const currentDomain = navigationDomainOf(currentView)
  return (
    <nav className="app-sidebar-nav" aria-label="主导航" data-testid="app-sidebar">
      <div className="app-sidebar-brand">
        <BrandLockup compact={collapsed} subtitle="企业运营智能体平台" />
      </div>
      <div className="app-domain-list">
        {domains.map((domain) => {
          const Icon = VIEWS[domain.entryView].icon
          const active = currentDomain?.id === domain.id
          return (
            <button
              key={domain.id}
              type="button"
              className={`app-sidebar-item${active ? ' app-sidebar-item-active' : ''}`}
              aria-current={active ? 'page' : undefined}
              aria-label={domain.label}
              title={`${domain.label} · ${domain.description}`}
              onClick={() => {
                if (!active) onNavigate(domain.entryView)
              }}
              data-testid={`nav-domain-${domain.id}`}
            >
              <span className="app-sidebar-item-icon">
                <Icon />
              </span>
              {!collapsed && <span className="app-sidebar-item-label">{domain.label}</span>}
            </button>
          )
        })}
      </div>
      {!collapsed && (
        <p className="app-sidebar-footnote">
          读操作保留来源，写操作保留审批与复核记录。
        </p>
      )}
    </nav>
  )
}

/** 当前业务域内的页面导航。窄屏保持横向可滚动，不另开一层抽屉。 */
export function AppContextNav({
  currentView,
  permissions,
  onNavigate,
}: Pick<Props, 'currentView' | 'permissions' | 'onNavigate'>) {
  const domains = visibleNavigationDomains(permissions)
  const domain = domains.find((candidate: NavigationDomain) => candidate.views.includes(currentView as View))
  if (!domain || domain.views.length < 2) return null

  return (
    <nav className="app-context-nav" aria-label={`${domain.label}导航`} data-testid={`context-nav-${domain.id}`}>
      <div className="app-context-track">
        {domain.groups.map((group) => (
          <div className="app-context-group" key={group.id} data-testid={`nav-group-${group.id}`}>
            {domain.groups.length > 1 && group.label && (
              <span className="app-context-group-label">{group.label}</span>
            )}
            {group.items.map((item) => {
              const active = currentView === item.view
              return (
                <button
                  key={item.view}
                  type="button"
                  className={`app-context-item${active ? ' app-context-item-active' : ''}`}
                  aria-current={active ? 'page' : undefined}
                  title={viewTitle(item.view)}
                  onClick={() => onNavigate(item.view)}
                  data-testid={`nav-${item.view}`}
                >
                  {item.label}
                </button>
              )
            })}
          </div>
        ))}
      </div>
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
