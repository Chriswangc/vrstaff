/**
 * App.tsx — 应用壳
 *
 * 重构后布局 (员工为一级对象):
 *   ┌────┬─────────────────────────────────┐
 *   │    │  TopBar (面包屑 + 操作)         │
 *   │ L  ├─────────────────────────────────┤
 *   │ e  │  Content (按 view 渲染)         │
 *   │ f  │   - employees: 员工名册卡阵      │  ← 首屏
 *   │ t  │   - workspace: 员工工作台       │  ← 需 activeEmployeeId
 *   │ N  │   - chat: Sidebar + ChatWindow  │
 *   │ a  │   - 其余单栏                     │
 *   │ v  │                                 │
 *   └────┴─────────────────────────────────┘
 *
 * ⭐ view 的类型来自 views.ts (单一真相源)。此前 View 联合在
 *   LeftNav / navigation / TopBar 各声明一份, 加视图要改三处。
 */

import { lazy, Suspense, useEffect, useState } from 'react'
import { Layout, Tabs, Empty, Spin } from 'antd'
import LeftNav from './components/LeftNav'
import TopBar, { type ViewAction } from './components/TopBar'
import ChatWindow from './components/ChatWindow'
import Sidebar from './components/Sidebar'
import UserManager from './components/UserManager'
import TeamManager from './components/TeamManager'
import RoleManager from './components/RoleManager'
import DocumentManager from './components/DocumentManager'
import ExtensionManager from './components/ExtensionManager'
import LoginPage from './components/LoginPage'
// ⭐ 懒加载两个重型视图: @ant-design/charts (图表引擎) 与 @antv/g6 (图谱引擎)
//   各约 1-2MB, 但分别只有 dashboard / graph 视图用到。静态导入会让首屏
//   背上这两笔体积; 改为进入对应视图时才拉取 (graphLabels 的拆分使这成为
//   可能, 见 components/graphLabels.ts 头部注释)。
const DashboardView = lazy(() => import('./components/DashboardView'))
const GraphView = lazy(() => import('./components/GraphView'))
import EmployeesRoster from './components/EmployeesRoster'
import VirtualOffice from './components/VirtualOffice'
import EmployeeWorkspace from './components/EmployeeWorkspace'
import WorkforceView from './components/WorkforceView'
import { useAuthStore } from './stores/auth'
import { useConversationStore } from './stores/conversation'
import { useChatStore } from './stores/chat'
import { useDocumentsStore } from './stores/documents'
import { useNavigationStore } from './stores/navigation'
import { useProfileStore } from './stores/profile'
import { useWorkforceStore } from './stores/workforce'
import { setUnauthorizedHandler, clearTokens } from './api/client'
import type { View } from './views'

const { Content } = Layout

/** 懒加载视图的分块加载占位 (dashboard / graph) */
function ViewLoading() {
  return (
    <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 120 }}>
      <Spin />
    </div>
  )
}

export default function App() {
  // ⭐ 首屏是员工名册 —— 员工是这套系统的一等对象
  const [view, setView] = useState<View>('employees')
  const [activeEmployeeId, setActiveEmployeeId] = useState<string | null>(null)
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
  const employees = useWorkforceStore((s) => s.employees)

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

  // ⭐ 跨视图跳转 (引用来源 → 知识库对应文档; 名册卡 → 员工工作台)
  //   view / activeEmployeeId 是本组件的 useState, 而发起方在组件树另一侧,
  //   拿不到 setState —— 所以走 navigation store 中转。
  //   订阅的是 pendingView / pendingEmployeeId 这**两个字段**, 跳转完成后
  //   立刻 consume 清空, 否则每次 App 重渲染都会重复 setView。
  const pendingView = useNavigationStore((s) => s.pendingView)
  const pendingEmployeeId = useNavigationStore((s) => s.pendingEmployeeId)
  useEffect(() => {
    if (!pendingView) return
    if (pendingEmployeeId) setActiveEmployeeId(pendingEmployeeId)
    setView(pendingView)
    const nav = useNavigationStore.getState()
    nav.consumeEmployee()
    nav.consumeView()
  }, [pendingView, pendingEmployeeId])

  // ⚠️ 所有 hook 必须在任何早返回**之前**注册。
  //   这段注释对应 tests/appHooksOrder.test.ts 的守卫: 一旦有 hook 落到
  //   `if (!user) return <LoginPage/>` 之后, 未登录时少注册、登录后多注册,
  //   React 直接抛 "Rendered more hooks than during the previous render" 整页白屏。

  // 未登录 → 渲染登录页 (所有 hooks 都已注册后再早返回)
  if (!user || mustChangePassword) {
    return <LoginPage />
  }

  // 动作按需取: 稳定引用, 无需订阅
  const convActions = useConversationStore.getState()

  const activeEmployee = activeEmployeeId
    ? (employees.find((e) => e.employee_id === activeEmployeeId) ?? null)
    : null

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
    <Layout style={{ height: '100dvh' }}>
      {/* dvh 而非 vh: 移动端浏览器地址栏收展时 100vh 会高出一截, 布局跳动 */}
      <LeftNav
        view={view}
        onViewChange={setView}
        activeEmployeeId={activeEmployeeId}
        onEmployeeSelect={setActiveEmployeeId}
        collapsed={navCollapsed}
        onCollapsedChange={setNavCollapsed}
      />
      <Layout style={{ overflow: 'hidden', background: 'var(--bg-app)' }}>
        <TopBar
          view={view}
          actions={actions}
          titleOverride={view === 'workspace' ? (activeEmployee?.display_name ?? null) : null}
        />
        <Content
          // ⭐ key={view}: 切视图重挂内容区, 触发 .view-enter 入场动效。
          //   只动 transform/opacity, 320ms 一次; 各视图组件本来就是按 view
          //   条件渲染的, 重挂载成本与现状相同。
          key={view}
          className="view-enter"
          style={{
            overflow: 'hidden',
            background: 'var(--bg-app)',
            // ⚠️ minHeight:0 是"输入框钉底"的前提, 不是可选项。
            //   antd 的 Content 是 flex:auto(高度由内容决定), 不置 0 的话
            //   子元素的 height:100% 就成了循环依赖(百分比高度依赖父级,
            //   父级高度又由内容算), 浏览器只能按内容高度解析 —— 表现就是
            //   输入框贴在消息下方"浮"着, 而不是钉在窗口底部。
            minHeight: 0,
          }}
        >
          {view === 'employees' && <EmployeesRoster />}

          {view === 'office' && <VirtualOffice />}

          {view === 'workspace' &&
            (activeEmployee ? (
              <EmployeeWorkspace employee={activeEmployee} />
            ) : (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%' }}>
                <Empty
                  description={
                    <span style={{ color: 'var(--text-secondary)' }}>
                      先从左侧选一个员工，或回
                      <a
                        onClick={() => setView('employees')}
                        style={{ color: 'var(--brand-text)', marginLeft: 4, cursor: 'pointer' }}
                      >
                        名册
                      </a>
                      挑一位。
                    </span>
                  }
                />
              </div>
            ))}

          {view === 'chat' && (
            // flex:1 + minHeight:0 让这一行在 Content 里占满剩余高度,
            // 高度才变成**确定值**, ChatWindow 内部的 height:100% 才有意义。
            <div style={{ display: 'flex', flex: 1, minHeight: 0, height: '100%' }}>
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

          {view === 'tasks' && <WorkforceView initialTab="tasks" />}
          {view === 'approvals' && <WorkforceView initialTab="approvals" />}
          {view === 'docs' && <DocumentManager />}
          {view === 'graph' && (
            <Suspense fallback={<ViewLoading />}>
              <GraphView />
            </Suspense>
          )}
          {view === 'extensions' && <ExtensionManager />}
          {view === 'dashboard' && (
            <Suspense fallback={<ViewLoading />}>
              <DashboardView />
            </Suspense>
          )}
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
