/**
 * App.tsx — 应用壳
 *
 * 重构后布局 (企业仪表盘风):
 *   ┌────┬─────────────────────────────────┐
 *   │    │  TopBar (面包屑 + 操作)         │
 *   │ L  ├─────────────────────────────────┤
 *   │ e  │  Content (按 view 渲染)         │
 *   │ f  │   - chat: Sidebar + ChatWindow  │
 *   │ t  │   - docs/graph/weknora: 单栏     │
 *   │ N  │                                 │
 *   │ a  │                                 │
 *   │ v  │                                 │
 *   └────┴─────────────────────────────────┘
 */

import { useEffect, useState } from 'react'
import { Layout, Tabs } from 'antd'
import LeftNav, { type View } from './components/LeftNav'
import TopBar, { type ViewAction } from './components/TopBar'
import ChatWindow from './components/ChatWindow'
import Sidebar from './components/Sidebar'
import UserManager from './components/UserManager'
import TeamManager from './components/TeamManager'
import RoleManager from './components/RoleManager'
import DocumentManager from './components/DocumentManager'
import GraphView from './components/GraphView'
import ExtensionManager from './components/ExtensionManager'
import LoginPage from './components/LoginPage'
import DashboardView from './components/DashboardView'
import { useAuthStore } from './stores/auth'
import { useConversationStore } from './stores/conversation'
import { useDocumentsStore } from './stores/documents'
import { setUnauthorizedHandler, clearTokens } from './api/client'

const { Content } = Layout

export default function App() {
  const [view, setView] = useState<View>('dashboard')
  const [navCollapsed, setNavCollapsed] = useState(false)

  const conversationStore = useConversationStore()
  const documentsStore = useDocumentsStore()
  const authStore = useAuthStore()
  const { user, mustChangePassword } = authStore

  // 路由守卫: 启动时从 localStorage 恢复登录态
  // ⭐ 只在用户已登录时才设置 unauthorized handler,
  //    避免登录前的残留 401 请求把刚存入的新 token 清掉
  useEffect(() => {
    authStore.initFromStorage()
  }, [])

  useEffect(() => {
    if (!user) return
    setUnauthorizedHandler(() => {
      console.warn('[VRstaff] 401 — token 失效, 清除并跳转登录页')
      clearTokens()
      localStorage.removeItem('vrstaff_user')
      window.location.reload()
    })
  }, [user])

  // 加载会话列表 (登录后才有意义)
  useEffect(() => {
    if (user && !mustChangePassword) {
      conversationStore.loadFromServer()
    }
  }, [user, mustChangePassword])

  // 视图切换时拉文档
  useEffect(() => {
    if (user && !mustChangePassword && view === 'docs') {
      documentsStore.fetchDocuments()
    }
  }, [view, user, mustChangePassword])

  // 未登录 → 渲染登录页 (所有 hooks 都已注册后再早返回)
  if (!user || mustChangePassword) {
    return <LoginPage />
  }

  const { conversations, activeConversationId } = conversationStore

  // 每个视图的操作按钮 (顶部右侧)
  const actions: ViewAction[] = (() => {
    switch (view) {
      case 'chat':
        return [
          {
            key: 'new-chat',
            label: '新建会话',
            onClick: () => conversationStore.create(),
            primary: true,
          },
        ]
      case 'docs':
        return [
          {
            key: 'refresh-docs',
            label: '刷新列表',
            onClick: () => documentsStore.fetchDocuments(),
          },
        ]
      case 'graph':
        return []
      case 'extensions':
        return []
      case 'dashboard':
        return [
          {
            key: 'refresh-dashboard',
            label: '刷新大盘',
            onClick: () => window.dispatchEvent(new CustomEvent('dashboard:refresh')),
          },
        ]
      default:
        return []
    }
  })()

  return (
    <Layout style={{ height: '100vh' }}>
      <LeftNav
        view={view}
        onViewChange={setView}
        collapsed={navCollapsed}
        onCollapsedChange={setNavCollapsed}
      />
      <Layout style={{ overflow: 'hidden', background: 'var(--bg-app)' }}>
        <TopBar view={view} actions={actions} />
        <Content
          style={{
            overflow: 'hidden',
            background: 'var(--bg-app)',
          }}
        >
          {view === 'chat' && (
            <div style={{ display: 'flex', height: '100%' }}>
              <Sidebar
                conversations={conversations}
                activeId={activeConversationId}
                onSelect={(id) => {
                  conversationStore.setActive(id)
                  conversationStore.fetchMessages(id)
                }}
                onCreate={() => conversationStore.create()}
                onDelete={(id) => conversationStore.remove(id)}
                onRename={(id, title) => conversationStore.rename(id, title)}
              />
              <div style={{ flex: 1, minWidth: 0, overflow: 'hidden' }}>
                <ChatWindow />
              </div>
            </div>
          )}
          {view === 'docs' && <DocumentManager />}
          {view === 'graph' && <GraphView />}
          {view === 'extensions' && <ExtensionManager />}
          {view === 'dashboard' && <DashboardView />}
          {view === 'admin' && (
            <Tabs
              style={{ padding: '0 24px', background: 'var(--bg-canvas)', height: '100%' }}
              items={[
                { key: 'users', label: '用户管理', children: <UserManager /> },
                { key: 'teams', label: '团队管理', children: <TeamManager /> },
                { key: 'roles', label: '角色权限', children: <RoleManager /> },
              ]}
            />
          )}
        </Content>
      </Layout>
    </Layout>
  )
}
