/**
 * ============================================================
 * App.tsx — 应用壳 (2026-12-16 S5 工业运维工作台 · 单模块)
 * ============================================================
 *
 * ┌ TopNav 品牌条 (品牌位 + 用户菜单, **无页面导航**) ──────────────────┐
 * ├ ModuleRail (260px: 分组 + 设置) ┬ Content 主画布 ────────────────┐
 * │  会话（对话管理）                 │ 运行: 对话 / 任务台 / 审批中心    │
 * │  运行: 对话 / 任务 / 审批          │ 资产: 设备台账 (+设备详情抽屉)    │
 * │  资产: 设备                       │       知识 (文档/图谱抽屉)       │
 * │  知识: 文档 / 图谱                 │ 语义: 本体契约 / 对齐复核 /      │
 * │  语义: 本体契约 / 对齐 / 机理 / AO  │       机理规则 / AO 初稿导入     │
 * │  系统: 审计与观测                  │ 系统: 审计与观测 / 设置          │
 * │  底部: 设置                       │ [MessageDock] [AppDrawer]      │
 * └───────────────────────────────────┴────────────────────────────────┘
 *
 * ⭐ 2026-12-16 S5: 双模块（知识库 / 虚拟员工）收敛为单模块「运维工作台」：
 *   · 删 ModuleSwitch / VirtualOffice / ChiefHome / EmployeeWorkspace /
 *     EmployeesPage / 工作流面板 / 自主运行面板（计划决策 13）。
 *   · 详情仍走全局右抽屉（AppDrawer）；设备详情抽屉 kind = 'device'。
 *   · `docs` / `graph` 是**抽屉型**视图 —— 永远不成为画布。
 */

import { useCallback, useEffect, useState } from 'react'
import { Layout, Tabs, Empty } from 'antd'
import TopNav from './components/TopNav'
import ModuleRail from './shell/ModuleRail'
import MessageDock from './components/MessageDock'
import AppDrawer from './components/AppDrawer'
import UserManager from './components/UserManager'
import TeamManager from './components/TeamManager'
import RoleManager from './components/RoleManager'
import ExtensionManager from './components/ExtensionManager'
import LoginPage from './components/LoginPage'
import ChatRetrievalPage from './components/pages/ChatRetrievalPage'
import SettingsPage from './components/SettingsPage'
import OrchestrationPage from './components/pages/OrchestrationPage'
import ObservabilityPage from './components/pages/ObservabilityPage'
import WorkforceView from './components/WorkforceView'
import DevicesPage from './components/pages/DevicesPage'
import OntologyContractPage from './components/pages/OntologyContractPage'
import AlignmentsPage from './components/pages/AlignmentsPage'
import MechanismPage from './components/pages/MechanismPage'
import DraftImportPage from './components/pages/DraftImportPage'
import { useAuthStore } from './stores/auth'
import { useConversationStore } from './stores/conversation'
import { useNavigationStore } from './stores/navigation'
import { useDrawerStore } from './stores/drawer'
import { useProfileStore } from './stores/profile'
import { useNarrowViewport } from './hooks/useNarrowViewport'
import { setUnauthorizedHandler, clearTokens } from './api/client'
import { VIEWS, viewTitle, type View } from './views'
import { resolveNavigation } from './shell/navigation'

const { Content, Header } = Layout

/** 模块 id（单模块，保留常量便于导航纯函数签名稳定） */
const MODULE = 'ops' as const

export default function App() {
  const [view, setView] = useState<View>('chat')
  const [navCollapsed, setNavCollapsed] = useState(false)
  /* ⭐ 窄屏 (<768px) 时左栏是**覆盖层**, 顶栏的汉堡钮控制它是否展开。 */
  const narrow = useNarrowViewport()
  const [railOpen, setRailOpen] = useState(false)

  const user = useAuthStore((s) => s.user)
  const mustChangePassword = useAuthStore((s) => s.mustChangePassword)

  // 路由守卫: 启动时从 localStorage 恢复登录态
  useEffect(() => {
    useAuthStore.getState().initFromStorage()
  }, [])

  // ⭐ 恢复登录态之后**现查一次**当前用户（角色变了刷新页面就生效）。
  useEffect(() => {
    void useAuthStore.getState().refreshUser()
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

  // 拉领域展示文案 (空态欢迎语 + 快捷推荐词)
  useEffect(() => {
    if (user && !mustChangePassword) {
      useProfileStore.getState().fetchProfile()
    }
  }, [user, mustChangePassword])

  // ⭐ 跨视图跳转 (引用来源 → 文档抽屉; 通知 → 任务台等)
  const pendingView = useNavigationStore((s) => s.pendingView)

  const openDrawer = useDrawerStore((s) => s.open)
  const closeDrawer = useDrawerStore((s) => s.close)

  /**
   * ⭐ 统一的"去某处"入口。
   * 规则本身在 shell/navigation.ts 的**纯函数**里 (resolveNavigation)。
   */
  const navigate = useCallback(
    (v: View) => {
      // ⭐ 总是取走 pendingDocId（resolveNavigation 内部只对 docs 用这个 id）。
      const docId = useNavigationStore.getState().consumePendingDoc()
      const r = resolveNavigation(v, MODULE, docId)

      // 窄屏覆盖层: 任何一次导航都收起左栏
      setRailOpen(false)

      // 抽屉型视图 (docs / graph): 开右抽屉, **画布不动**
      if (r.drawer) {
        openDrawer(r.drawer, r.drawerPayload)
        return
      }

      // 切画布 ⇒ 收起抽屉（抽屉非模态，开着会盖住新画布）
      closeDrawer()

      if (r.canvas) setView(r.canvas)
    },
    [openDrawer, closeDrawer],
  )

  useEffect(() => {
    if (!pendingView) return
    navigate(pendingView)
    useNavigationStore.getState().consumeView()
  }, [pendingView, navigate])

  /* ⭐ 窄屏覆盖层左栏: ESC 也能收起 (键盘可达)。 */
  useEffect(() => {
    if (!railOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'Esc') setRailOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [railOpen])

  /* ⭐ 视口变宽 ⇒ 左栏回到常驻形态 ⇒ 覆盖层的"展开"状态必须复位。 */
  useEffect(() => {
    if (!narrow) setRailOpen(false)
  }, [narrow])

  // ⚠️ 所有 hook 必须在任何早返回**之前**注册 (tests/appHooksOrder.test.ts)。

  // 未登录 → 渲染登录页 (所有 hooks 都已注册后再早返回)
  if (!user || mustChangePassword) {
    return <LoginPage />
  }

  /* ⭐ 对话画布底部钉着**输入框** ⇒ 右下角通知 FAB 必须抬到它上方。 */
  const hasBottomComposer = view === 'chat'

  return (
    <Layout className="fe-layout-full">
      <Header className="topnav-shell fe-topnav-header">
        {/* ⭐ 窄屏: 顶栏出汉堡入口 (左栏覆盖层的唯一入口) */}
        <TopNav
          narrow={narrow}
          railOpen={railOpen}
          onToggleRail={() => setRailOpen((v) => !v)}
          moduleLabel="运维工作台"
          contextLabel={VIEWS[view].label === '对话' ? '运维对话' : viewTitle(view)}
        />
      </Header>
      <Layout className="fe-layout-fill">
        <ModuleRail
          view={view}
          collapsed={navCollapsed}
          onCollapsedChange={setNavCollapsed}
          onNavigate={(v) => navigate(v)}
          overlay={narrow}
          overlayOpen={narrow && railOpen}
          onOverlayClose={() => setRailOpen(false)}
        />
        <Layout className="fe-layout-fill">
          <Content
            // ⭐ key={view}: 切页面重挂内容区, 触发 .view-enter 入场动效 (250ms)。
            key={view}
            className={`view-enter${hasBottomComposer ? ' content--composer' : ''} fe-content-fill`}
          >
            {/* ---------- 运行 ---------- */}
            {view === 'chat' && <ChatRetrievalPage />}
            {view === 'tasks' && <OrchestrationPage initialTab="tasks" />}
            {view === 'approvals' && <WorkforceView initialTab="approvals" />}

            {/* ---------- 资产 ---------- */}
            {view === 'devices' && <DevicesPage />}

            {/* ---------- 语义 ---------- */}
            {view === 'ontology' && <OntologyContractPage />}
            {view === 'alignments' && <AlignmentsPage />}
            {view === 'mechanism' && <MechanismPage />}
            {view === 'draft-import' && <DraftImportPage />}

            {/* ---------- 系统 ---------- */}
            {view === 'observability' && <ObservabilityPage />}
            {view === 'settings' && <SettingsPage onNavigate={(v) => navigate(v)} />}
            {view === 'extensions' && <ExtensionManager />}
            {view === 'admin' && (
              <Tabs
                className="fe-tabs-page"
                items={[
                  { key: 'users', label: '用户管理', children: <UserManager /> },
                  { key: 'teams', label: '团队管理', children: <TeamManager /> },
                  { key: 'roles', label: '角色权限', children: <RoleManager /> },
                ]}
              />
            )}

            {/* 兜底: 未知画布 (理论上不会出现 —— VIEWS 覆盖全部 View) */}
            {!VIEWS[view] && (
              <div className="app-empty-state">
                <Empty description={<span className="app-empty-hint">未知视图</span>} />
              </div>
            )}

            {/* 右下角通知 FAB (纯通知, 不跳页) */}
            <MessageDock />

            {/* ⭐ 全局右侧抽屉 —— 唯一的详情载体 */}
            <AppDrawer />
          </Content>
        </Layout>
      </Layout>
    </Layout>
  )
}
