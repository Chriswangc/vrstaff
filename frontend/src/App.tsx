/**
 * ============================================================
 * App.tsx — 应用壳 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ┌ TopNav 品牌条 (品牌位 + 用户菜单, **无页面导航**) ──────────────────┐
 * ├ ModuleRail (260px: 模块切换 + 分组 + 设置) ┬ Content 主画布 ────────┐
 * │  [知识库][虚拟员工]                        │  (无页头; 知识库侧其余入口  │
 * │  知识库: 会话（对话管理）                   │   由 SettingsPage 承载)    │
 * │  虚拟员工: 工位 / 编排 / 审批 / 观测         │  [MessageDock]      │
 * │  底部: 设置                                │  [AppDrawer]        │
 * └─────────────────────────────────────────────┴─────────────────────┘
 * ⭐ 2026-12-15: 知识库与虚拟员工仍是**并列的两个大模块**、左栏顶部可切换；
 *   知识库模式默认主画布是知识问答(chat)，左栏只留「会话（对话管理）」+
 *   底部「设置」；其余知识库侧入口由 SettingsPage 分组折叠承载（功能实现不变）；
 *   虚拟员工保留自己的左栏导航。
 *
 * ⭐⭐ 与上一轮的三栏架构相比, 结构性变化:
 *   1. **模块是一等公民**: `module` 是 state, 两个模块各记各的最后画布,
 *      来回切不丢位置 (SPEC US-1)。
 *   2. **顶栏不再承担导航**: 六大一级页按钮全部撤下, 导航面只剩左栏一条。
 *   3. **没有页头标题条**: `TopBar` 组件退场 —— 标题由左栏分组与画布自己承担。
 *   4. **详情走右抽屉**: `AppDrawer` 是唯一的详情载体 (SPEC US-2/US-3/US-4)。
 *
 * ⭐ 视图 id 与画布的映射:
 *   `docs` / `graph` 是**抽屉型**视图 —— 它们永远不成为画布, 只开抽屉。
 *   `tasks` / `dashboard` 是**深链**视图 —— 画布渲染成编排页/观测页并激活对应页签。
 */

import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { Layout, Tabs, Empty } from 'antd'
import TopNav from './components/TopNav'
import ModuleRail from './shell/ModuleRail'
import MessageDock from './components/MessageDock'
import AppDrawer from './components/AppDrawer'
import UserManager from './components/UserManager'
import TeamManager from './components/TeamManager'
import RoleManager from './components/RoleManager'
import AutonomySwitches from './components/AutonomySwitches'
import ExtensionManager from './components/ExtensionManager'
import LoginPage from './components/LoginPage'
import VirtualOffice from './components/VirtualOffice'
import ChiefHome from './components/ChiefHome'
import EmployeeWorkspace from './components/EmployeeWorkspace'
import WorkforceView from './components/WorkforceView'
import EmployeesPage from './components/pages/EmployeesPage'
import ChatRetrievalPage from './components/pages/ChatRetrievalPage'
import SettingsPage from './components/SettingsPage'
import OntologyView from './components/OntologyView'
import OrchestrationPage from './components/pages/OrchestrationPage'
import ObservabilityPage from './components/pages/ObservabilityPage'
// ⭐ 懒加载两个重型视图: @ant-design/charts (图表引擎) 与 @antv/g6 (图谱引擎)
//   各约 1-2MB, 但分别只有 dashboard / graph / orchestration(DAG) 视图用到。
const DashboardView = lazy(() => import('./components/DashboardView'))
import { useAuthStore } from './stores/auth'
import { useConversationStore } from './stores/conversation'
import { useChatStore } from './stores/chat'
import { useDocumentsStore } from './stores/documents'
import { useNavigationStore } from './stores/navigation'
import { useDrawerStore } from './stores/drawer'
import { useProfileStore } from './stores/profile'
import { useWorkforceStore } from './stores/workforce'
import { useNarrowViewport } from './hooks/useNarrowViewport'
import { setUnauthorizedHandler, clearTokens } from './api/client'
import { VIEWS, type Module, type View, CANVAS_TAB_VIEWS } from './views'
import { resolveNavigation } from './shell/navigation'

const { Content, Header } = Layout

/** 懒加载视图的分块加载占位 (dashboard) */
function ViewLoading() {
  return (
    <div className="app-view-loading">
      <span className="skeleton app-skeleton-bar" />
    </div>
  )
}

export default function App() {
  // ⭐⭐ 模块与画布 (2026-10-29):
  //   module        = 当前在哪个模块
  //   canvasByModule= 每个模块各自的画布 (来回切不丢位置)
  const [module, setModule] = useState<Module>('knowledge')
  const [canvasByModule, setCanvasByModule] = useState<Record<Module, View>>({
    knowledge: 'chat',
    workforce: 'office',
  })
  const [activeEmployeeId, setActiveEmployeeId] = useState<string | null>(null)
  const [navCollapsed, setNavCollapsed] = useState(false)
  /* ⭐ 2026-11-19 批次 UX-v2 (PRD F-03): 窄屏 (<768px) 时左栏是**覆盖层**,
     顶栏的汉堡钮控制它是否展开。宽屏下这两个状态都不起作用。 */
  const narrow = useNarrowViewport()
  const [railOpen, setRailOpen] = useState(false)

  // moduleRef: navigate() 需要读"当前模块", 但它被 useCallback 包着,
  // 直接依赖 module 会让回调随每次切换重建 (传给左栏 ⇒ 子树重渲染)。
  // ref 让回调保持稳定, 又永远读到最新值。
  const moduleRef = useRef<Module>('knowledge')
  const view = canvasByModule[module]

  // ⭐ 打字机性能关键 (与 ChatWindow 的 selector 同理):
  //   无 selector 的 store 订阅等于订阅**全部** state。流式期间每个 token
  //   都 set 一次, App 整棵子树会跟着重渲染。这里只订阅真正用到的字段;
  //   动作 (create/setActive/...) 是稳定引用, 用 getState() 按需取。
  const user = useAuthStore((s) => s.user)
  const mustChangePassword = useAuthStore((s) => s.mustChangePassword)
  const conversations = useConversationStore((s) => s.conversations)
  const activeConversationId = useConversationStore((s) => s.activeConversationId)
  const employees = useWorkforceStore((s) => s.employees)

  // 路由守卫: 启动时从 localStorage 恢复登录态
  useEffect(() => {
    useAuthStore.getState().initFromStorage()
  }, [])

  // ⭐⭐ 8-O: 恢复登录态之后**现查一次**当前用户。
  // 背景: localStorage 里的 user 是**登录那一刻**的快照, 而后端每个请求都
  // 现查 user_roles ⇒ 管理员改了角色后, 后端立刻生效、界面却要重新登录
  // 才看得到(提权时「运行」按钮不出现, 降权时按钮还在但点了就 403)。
  // ⇒ 这个调用让「刷新页面」就足以拿到最新角色与权限。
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
  // ⭐ 随登录拉一次即可, 不随会话/视图重拉。
  useEffect(() => {
    if (user && !mustChangePassword) {
      useProfileStore.getState().fetchProfile()
    }
  }, [user, mustChangePassword])

  // ⭐⭐ 跨视图跳转 (引用来源 → 文档抽屉; 工位栏 → 员工工作台)
  //   订阅 pendingView / pendingEmployeeId 这**两个字段**, 跳转完成后
  //   立刻 consume 清空, 否则每次 App 重渲染都会重复 setView。
  const pendingView = useNavigationStore((s) => s.pendingView)
  const pendingEmployeeId = useNavigationStore((s) => s.pendingEmployeeId)

  const openDrawer = useDrawerStore((s) => s.open)
  const closeDrawer = useDrawerStore((s) => s.close)

  /**
   * ⭐ 统一的"去某处"入口。
   *
   * ⭐⭐ 规则本身在 shell/navigation.ts 的**纯函数**里 (resolveNavigation):
   *   模块归属 / 抽屉 vs 画布 / 深链折叠 三条规则都在那儿, 可被单测逐 view 断言。
   *   这里只负责把解析结果落到 state 上 —— 规则改了不用动这个文件。
   */
  const navigate = useCallback(
    (v: View, employeeId?: string | null) => {
      // ⭐ 8-W: **总是**取走 pendingDocId, 不看目标视图是不是 docs。
      //   此前只在 v === 'docs' 时才取 ⇒ 一次"跳到非 docs 视图"的定位请求
      //   (jumpToDocument(docId, 'chat')) 会把 docId 留在 store 里,
      //   下次打开文档抽屉时它被当成"引用来源点进来的那一份"
      //   ⇒ 用户点"文档管理"却直接看到了某一份文档。
      //   resolveNavigation 内部只对 docs 用这个 id, 所以多取走是安全的。
      const docId = useNavigationStore.getState().consumePendingDoc()
      const r = resolveNavigation(v, moduleRef.current, docId)

      moduleRef.current = r.module
      setModule(r.module)

      /* ⭐ 窄屏覆盖层: **任何**一次导航都收起左栏 (选了画布入口, 也要选
         抽屉型入口 —— 否则左栏的遮罩把画布盖着, 用户以为点不动)。 */
      setRailOpen(false)

      // 抽屉型视图 (docs / graph): 开右抽屉, **画布不动**
      if (r.drawer) {
        openDrawer(r.drawer, r.drawerPayload)
        return
      }

      /* ⭐⭐⭐ F-02 (2026-11-19 批次 UX-v2): 切画布 ⇒ 收起覆盖层抽屉。
       *   此前 70vw 的知识图谱抽屉开着之后**一直**开着 (实测 8 个视图的
       *   截图里它都盖着画布) ⇒ 用户点了左栏"像没反应"。
       *   ⚠ 这里判的是**解析结果** `r.drawer` (null ⇒ 这次是换画布),
       *     **不是**重新判断 nav 槽位 —— 后者会把"抽屉 vs 画布"的判断
       *     变成第二个主人 (moduleDeepLink.test.ts 守的正是这一条:
       *     `nav === 'drawer'` 的分支只允许出现在 shell/navigation.ts)。 */
      closeDrawer()

      if (r.canvas) {
        setCanvasByModule((prev) => ({ ...prev, [r.module]: r.canvas as View }))
      }
      if (employeeId !== undefined) setActiveEmployeeId(employeeId)
    },
    [openDrawer, closeDrawer],
  )

  /** 切换顶部模块 (知识库 / 虚拟员工)。各模块各自记住最后画布。 */
  const switchModule = useCallback((m: Module) => {
    moduleRef.current = m
    setModule(m)
    // 窄屏覆盖层: 切模块后左栏收起 (否则左栏盖住新模块的画布)
    setRailOpen(false)
  }, [])

  const openEmployee = useCallback(
    (employeeId: string) => {
      setActiveEmployeeId(employeeId)
      moduleRef.current = 'workforce'
      setModule('workforce')
      setCanvasByModule((prev) => ({ ...prev, workforce: 'workspace' }))
      setRailOpen(false)
      // ⭐ 换画布 ⇒ 抽屉让位 (与 navigate 同一条纪律)
      closeDrawer()
    },
    [closeDrawer],
  )

  useEffect(() => {
    if (!pendingView) return
    if (pendingEmployeeId) setActiveEmployeeId(pendingEmployeeId)
    navigate(pendingView)
    const nav = useNavigationStore.getState()
    nav.consumeEmployee()
    nav.consumeView()
  }, [pendingView, pendingEmployeeId, navigate])

  /* ⭐ 窄屏覆盖层左栏: ESC 也能收起 (键盘可达 —— TEAM.md §3-7)。 */
  useEffect(() => {
    if (!railOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'Esc') setRailOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [railOpen])

  /* ⭐ 视口变宽 ⇒ 左栏回到常驻形态 ⇒ 覆盖层的"展开"状态必须复位,
     否则下一次变窄时它会**莫名其妙地自己弹出来**。 */
  useEffect(() => {
    if (!narrow) setRailOpen(false)
  }, [narrow])

  // ⚠️ 所有 hook 必须在任何早返回**之前**注册 (tests/appHooksOrder.test.ts)。
  //   一旦有 hook 落到早返回之后, React 直接抛
  //   "Rendered more hooks than during the previous render" 整页白屏。

  // 未登录 → 渲染登录页 (所有 hooks 都已注册后再早返回)
  if (!user || mustChangePassword) {
    return <LoginPage />
  }

  const activeEmployee = activeEmployeeId
    ? (employees.find((e) => e.employee_id === activeEmployeeId) ?? null)
    : null

  /* ⭐ 这些画布底部钉着**输入框** (composer) ⇒ 右下角的通知 FAB 必须
     抬到它上方 (实测 1280×800 下 FAB 压住发送键 896px² ⇒ 发送键点不到)。
     ⇒ 由 .content--composer 把 --msgdock-bottom 抬到 108px (composer
     88px + 20px 间距); 其余画布仍贴右下角。 */
  const hasBottomComposer = view === 'chat' || view === 'workspace'
  const moduleLabel = module === 'knowledge' ? '知识库' : '数字员工'
  const contextLabel = view === 'chat' ? '知识问答' : VIEWS[view].label

  return (
    <Layout className="fe-layout-full">
      {/* dvh 而非 vh: 移动端浏览器地址栏收展时 100vh 会高出一截, 布局跳动 */}
      <Header className="topnav-shell fe-topnav-header" >
        {/* ⭐ 窄屏: 顶栏出汉堡入口 (左栏覆盖层的唯一入口) */}
        <TopNav
          narrow={narrow}
          railOpen={railOpen}
          onToggleRail={() => setRailOpen((v) => !v)}
          moduleLabel={moduleLabel}
          contextLabel={contextLabel}
        />
      </Header>
      <Layout className="fe-layout-fill">
        {/* 左栏自带 Sider (width/collapsedWidth 是 props, 读不到 CSS var,
            宽度真相源 = views.ts 的 SIDER_WIDTH / SIDER_COLLAPSED) */}
        <ModuleRail
          module={module}
          view={view}
          activeEmployeeId={activeEmployeeId}
          collapsed={navCollapsed}
          onCollapsedChange={setNavCollapsed}
          onModuleChange={switchModule}
          onNavigate={(v) => navigate(v)}
          onOpenEmployee={openEmployee}
          /* ⭐ 窄屏: 左栏变覆盖层 (fixed ⇒ 画布占满 100vw) */
          overlay={narrow}
          overlayOpen={narrow && railOpen}
          onOverlayClose={() => setRailOpen(false)}
        />
        <Layout className="fe-layout-fill">
          <Content
            // ⭐ key={view}: 切页面重挂内容区, 触发 .view-enter 入场动效 (250ms)。
            key={view}
            // ⚠️ minHeight:0 是"输入框钉底"的前提, 不是可选项:
            //   antd 的 Content 是 flex:auto, 不置 0 的话子元素的
            //   height:100% 就成了循环依赖, 输入框会"浮"在消息下方。
            //   ⇒ 这几条声明住在样式层 (.fe-content-fill), 见 styles/shell.css。
            className={`view-enter${hasBottomComposer ? ' content--composer' : ''} fe-content-fill`}
          >
            {/* ---------- 知识库模块 ---------- */}
            {view === 'chat' && <ChatRetrievalPage />}

            {/* ⭐ 2026-12-15: 设置页 —— 知识库模式下收进来的其余功能入口 */}
            {view === 'settings' && <SettingsPage onNavigate={(v) => navigate(v)} />}

            {view === 'ontology' && <OntologyView />}

            {/* ---------- 虚拟员工模块 ---------- */}
            {view === 'office' && <VirtualOffice />}

            {view === 'chief' && <ChiefHome />}

            {view === 'workspace' &&
              (activeEmployee ? (
                <EmployeeWorkspace employee={activeEmployee} />
              ) : (
                <div className="app-empty-state">
                  <Empty
                    description={
                      <span className="app-empty-hint">
                        先从左侧「工位」组选一个员工，或回
                        <a
                          onClick={() => navigate('employees')}
                          className="app-empty-link"
                        >
                          全部员工
                        </a>
                        挑一位。
                      </span>
                    }
                  />
                </div>
              ))}

            {view === 'employees' && <EmployeesPage />}

            {view === 'orchestration' && <OrchestrationPage />}

            {/* ⭐ tasks / dashboard 是**深链**: 画布仍是编排页/观测页, 只是激活对应页签
                (页签值与 view id 同源 ⇒ views.ts::CANVAS_TAB_VIEWS) */}
            {view === 'tasks' && <OrchestrationPage initialTab={CANVAS_TAB_VIEWS.orchestration} />}

            {view === 'approvals' && <WorkforceView initialTab="approvals" />}

            {view === 'observability' && <ObservabilityPage />}

            {view === 'dashboard' && <ObservabilityPage initialTab={CANVAS_TAB_VIEWS.observability} />}

            {/* ---------- 设置区 (两模块共享) ---------- */}
            {view === 'extensions' && <ExtensionManager />}

            {view === 'admin' && (
              <Tabs
                /* 2026-11-07 F1: 底色统一走 --bg-app(层级靠描边与投影, 不靠
                   画布底色深浅差); 容器 padding 32 + 居中限宽 1600 =
                   workforce/obs/orch 同一口径 —— ⚠️ 根 padding 会同时作用于
                   页签条与面板, 所以子页容器只补垂直间距、不再带水平 padding
                   （否则 64px 双层留白）。 */
                className="fe-tabs-page"
                items={[
                  { key: 'users', label: '用户管理', children: <UserManager /> },
                  { key: 'teams', label: '团队管理', children: <TeamManager /> },
                  { key: 'roles', label: '角色权限', children: <RoleManager /> },
                  { key: 'autonomy', label: '自主运行', children: <AutonomySwitches /> },
                ]}
              />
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
