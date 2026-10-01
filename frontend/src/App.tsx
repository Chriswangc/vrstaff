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
import WorkforceView from './components/WorkforceView'
import { useAuthStore } from './stores/auth'
import { useConversationStore } from './stores/conversation'
import { useChatStore } from './stores/chat'
import { useDocumentsStore } from './stores/documents'
import { useNavigationStore } from './stores/navigation'
import { useProfileStore } from './stores/profile'
import { setUnauthorizedHandler, clearTokens } from './api/client'

const { Content } = Layout

export default function App() {
  const [view, setView] = useState<View>('dashboard')
  const [navCollapsed, setNavCollapsed] = useState(false)

  // ⭐⭐ 打字机性能关键 (与 ChatWindow 的 selector 同理):
  //   原来写 `useConversationStore()` / `useChatStore()` —— 无 selector,
  //   等于订阅**全部** state。流式期间每个 token 都 set 一次, 于是 App 整棵
  //   子树跟着重渲染: Sidebar 重建会话列表、ChatWindow 重建消息树,
  //   XMarkdown 对整篇回答重新解析 —— 打字机必然卡顿。
  //
  //   这里只订阅 App 自己真正用到的字段; 动作 (create/setActive/...) 是
  //   稳定引用, 用 getState() 按需取, 不必订阅。
  const user = useAuthStore((s) => s.user)
  const mustChangePassword = useAuthStore((s) => s.mustChangePassword)
  const conversations = useConversationStore((s) => s.conversations)
  const activeConversationId = useConversationStore((s) => s.activeConversationId)

  // 路由守卫: 启动时从 localStorage 恢复登录态
  // 只在用户已登录时才设置 unauthorized handler,
  //    避免登录前的残留 401 请求把刚存入的新 token 清掉
  useEffect(() => {
    useAuthStore.getState().initFromStorage()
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
      useConversationStore.getState().loadFromServer()
    }
  }, [user, mustChangePassword])

  // 视图切换时拉文档
  useEffect(() => {
    if (user && !mustChangePassword && view === 'docs') {
      useDocumentsStore.getState().fetchDocuments()
    }
  }, [view, user, mustChangePassword])

  // 拉领域展示文案 (空态欢迎语 + 快捷推荐词)
  //
  // ⭐ 随登录拉一次即可, 不随会话/视图重拉: 单域单部署下这些内容在进程
  //   生命周期内恒定, 重复拉只是白白多几个请求。
  //   取不到时 ChatWindow 会退化成"空态只显示输入框", 不影响手打提问。
  useEffect(() => {
    if (user && !mustChangePassword) {
      useProfileStore.getState().fetchProfile()
    }
  }, [user, mustChangePassword])

  // ⭐ 跨视图跳转 (引用来源 → 知识库对应文档)
  //   view 是本组件的 useState, 而发起方 (ChatWindow 内的来源面板) 在组件树
  //   另一侧, 拿不到 setView —— 所以走 navigation store 中转。
  //   订阅的是 pendingView 这**一个字段**, 跳转完成后立刻 consume 清空,
  //   否则每次 App 重渲染都会重复 setView。
  const pendingView = useNavigationStore((s) => s.pendingView)
  useEffect(() => {
    if (!pendingView) return
    setView(pendingView)
    useNavigationStore.getState().consumeView()
  }, [pendingView])

  // ⚠️ 所有 hook 必须在任何早返回**之前**注册。
  //   这行原本写在下面 `if (!user || mustChangePassword) return <LoginPage />`
  //   的后面 —— 于是未登录时不注册、登录后才注册, React 直接抛
  //   "Rendered more hooks than during the previous render" 整页白屏。
  //   症状与真正的逻辑错误毫无关联, 排障方向会被带偏到 store 上。
  //   (chatStore 现在只在下面的事件回调里按需取, 不再订阅。)

  // 未登录 → 渲染登录页 (所有 hooks 都已注册后再早返回)
  if (!user || mustChangePassword) {
    return <LoginPage />
  }

  // 动作按需取: 稳定引用, 无需订阅
  const convActions = useConversationStore.getState()

  // 每个视图的操作按钮 (顶部右侧)
  const actions: ViewAction[] = (() => {
    switch (view) {
      case 'chat':
        return [
          {
            key: 'new-chat',
            label: '新建会话',
            onClick: () => convActions.create(),
            primary: true,
          },
        ]
      case 'docs':
        return [
          {
            key: 'refresh-docs',
            label: '刷新列表',
            onClick: () => useDocumentsStore.getState().fetchDocuments(),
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
                  convActions.setActive(id)
                  convActions.fetchMessages(id)
                  // ⚠️ 转交卡片/思考指示是"刚刚这一轮"的瞬时态, 不属于会话数据。
                  //   不清的话, 在 A 会话触发过转人工后切到 B, B 的第一条消息上
                  //   会挂着 A 的转接动画 —— 用户看到一个从未发生的转接。
                  useChatStore.getState().resetTransient()
                }}
                onCreate={() => {
                  convActions.create()
                  useChatStore.getState().resetTransient()
                }}
                onDelete={(id) => {
                  convActions.remove(id)
                  useChatStore.getState().resetTransient()
                }}
                onRename={(id, title) => convActions.rename(id, title)}
              />
              <div style={{ flex: 1, minWidth: 0, overflow: 'hidden' }}>
                <ChatWindow />
              </div>
            </div>
          )}
          {view === 'workforce' && <WorkforceView />}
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
