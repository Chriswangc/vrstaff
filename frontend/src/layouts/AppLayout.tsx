/**
 * layouts/AppLayout.tsx — 登录后的应用外壳
 *
 * 组合顶栏、侧栏、路由内容与全局抽屉。当前页面完全由 URL 推导。
 */

import { useEffect, useState, type ReactNode } from 'react'
import { Layout } from 'antd'
import { useLocation, useNavigate } from 'react-router-dom'
import AppDrawer from '../components/AppDrawer'
import AppHeader from '../components/layout/AppHeader'
import AppSidebar, { AppContextNav } from '../components/layout/AppSidebar'
import { useNarrowViewport } from '../hooks/useNarrowViewport'
import { useAuthStore } from '../stores/auth'
import { useDrawerStore } from '../stores/drawer'
import { viewOfPath, viewPath, viewTitle, type View } from '../views'

const { Content, Header } = Layout

export default function AppLayout({ children }: { children: ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const narrow = useNarrowViewport()
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const permissions = useAuthStore((s) => s.user?.permissions)
  const closeDrawer = useDrawerStore((s) => s.close)

  const currentView = viewOfPath(location.pathname)
  const title = currentView ? viewTitle(currentView) : '页面不存在'

  useEffect(() => {
    if (!narrow) setMobileOpen(false)
  }, [narrow])

  const goToView = (view: View) => {
    closeDrawer()
    setMobileOpen(false)
    navigate(viewPath(view))
  }

  const toggleSidebar = () => {
    if (narrow) setMobileOpen((open) => !open)
    else setCollapsed((value) => !value)
  }

  return (
    <Layout className="fe-layout-full">
      <Header className="fe-topnav-header app-shell-header">
        <AppHeader
          title={title}
          collapsed={collapsed}
          narrow={narrow}
          mobileOpen={mobileOpen}
          onToggleSidebar={toggleSidebar}
        />
      </Header>
      <Layout className="fe-layout-fill">
        <AppSidebar
          currentView={currentView}
          permissions={permissions}
          collapsed={collapsed}
          narrow={narrow}
          mobileOpen={mobileOpen}
          onNavigate={goToView}
          onMobileClose={() => setMobileOpen(false)}
        />
        <Layout className="fe-layout-fill">
          <AppContextNav
            currentView={currentView}
            permissions={permissions}
            onNavigate={goToView}
          />
          <Content
            key={currentView ?? location.pathname}
            className="view-enter fe-content-fill"
          >
            {children}
          </Content>
        </Layout>
      </Layout>
      <AppDrawer />
    </Layout>
  )
}
