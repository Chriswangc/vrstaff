/**
 * ============================================================
 * shell/ModuleRail.tsx — 应用左栏 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ┌ 模块切换器 (知识库 / 虚拟员工) ──────────────────────────┐
 * │ 知识库: 会话 / 文档                                       │
 * │ 虚拟员工: 工位 / 编排 / 审批 / 观测                        │
 * │ ── 底部 ── 全局配置 / 拓展 / 管理                          │
 * └──────────────────────────────────────────────────────────┘
 *
 * ⭐⭐ 本组件是**名册 30s 轮询的唯一挂载点**:
 *   上一轮 StationRail / EmployeesRoster / ChiefHome / MessageDock 四处都会
 *   调 loadRoster (store 里靠"同一时刻只允许一次在飞"去重, 但那是**请求去重**,
 *   不是**触发点去重**)。本轮把触发点收敛到这一处:
 *   · 知识库模块里不渲染工位组 ⇒ 那一档根本不发起名册请求;
 *   · 虚拟员工模块里只由本组件起一个 30s 计时器。
 */

import { useEffect } from 'react'
import { Layout } from 'antd'
import { ApiOutlined, MenuFoldOutlined, MenuUnfoldOutlined, SettingOutlined, ToolOutlined } from '@ant-design/icons'
import ModuleSwitch from './ModuleSwitch'
import { RailGroup, RailItem } from './RailGroup'
import ConversationRailGroup from './ConversationRailGroup'
import DocumentRailGroup from './DocumentRailGroup'
import StationRailGroup from './StationRailGroup'
import { useWorkforceStore } from '../stores/workforce'
import { useDrawerStore } from '../stores/drawer'
import { useAuthStore } from '../stores/auth'
import { SIDER_WIDTH, SIDER_COLLAPSED, VIEWS, DRAWER_LABELS, canSee, railGroupsOf, type Module, type View } from '../views'

const { Sider } = Layout

interface Props {
  module: Module
  view: View
  activeEmployeeId: string | null
  collapsed: boolean
  onCollapsedChange: (c: boolean) => void
  onModuleChange: (m: Module) => void
  onNavigate: (v: View) => void
  onOpenEmployee: (employeeId: string) => void
  /**
   * ⭐ 2026-11-19 批次 UX-v2 (PRD F-03): 窄屏 (<768px) 时左栏不再是
   *   常驻 260px, 而是**覆盖层抽屉** (fixed, 画布占满 100vw)。
   */
  overlay?: boolean
  /** 覆盖层当前是否展开 (关着时滑出视口左侧) */
  overlayOpen?: boolean
  /** 点遮罩收起覆盖层 */
  onOverlayClose?: () => void
}

export default function ModuleRail({
  module,
  view,
  activeEmployeeId,
  collapsed,
  onCollapsedChange,
  onModuleChange,
  onNavigate,
  onOpenEmployee,
  overlay = false,
  overlayOpen = false,
  onOverlayClose,
}: Props) {
  const employees = useWorkforceStore((s) => s.employees)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)
  const openDrawer = useDrawerStore((s) => s.open)
  const user = useAuthStore((s) => s.user)
  const groups = railGroupsOf(module)

  /* ⭐ 覆盖层形态下**永远是展开的**: 覆盖层本来就是"按需唤出"的,
     再让用户在里面去折叠一次没有意义 (而且折叠态 64px 装不下列表)。
     ⚠️ 这个状态必须**一路传到底** (不只是 Sider 自己) —— 否则会出现
     "Sider 是 260px 宽, 里面却是 64px 图标态"的半截状态。 */
  const railCollapsed = collapsed && !overlay

  // ⭐ 30s 轻量轮询: 员工 busy/idle 由后端按活跃任务推导, 不轮询状态灯会
  //   停在进入页面那一刻。名册接口只返回几行, 代价可忽略。
  useEffect(() => {
    if (employees.length === 0) void loadRoster()
    const timer = window.setInterval(() => {
      void loadRoster()
    }, 30_000)
    return () => window.clearInterval(timer)
  }, [employees.length, loadRoster])

  return (
    <>
      {/* ⭐ 窄屏遮罩: 点它收起覆盖层 (窄屏下画布在左栏底下, 没有遮罩就点不到画布) */}
      {overlay && overlayOpen && (
        <div
          className="module-rail-scrim"
          data-testid="module-rail-scrim"
          aria-hidden="true"
          onClick={onOverlayClose}
        />
      )}
      <Sider
        width={SIDER_WIDTH}
        collapsedWidth={SIDER_COLLAPSED}
        /* ⭐ 覆盖层形态下永远是**展开**的: 覆盖层本来就是"按需唤出"的,
           再让用户在里面去折叠一次没有意义 (而且折叠态 64px 装不下列表)。 */
        collapsed={railCollapsed}
        collapsible
        trigger={null}
        className={
          `module-rail` +
          (overlay ? ' module-rail-overlay' : '') +
          (overlay && overlayOpen ? ' module-rail-overlay-open' : '')
        }
        data-testid="module-rail"
      >
        <div className="module-rail-head">
          <ModuleSwitch module={module} collapsed={railCollapsed} onModuleChange={onModuleChange} />
          <button
            type="button"
            className="module-rail-collapse"
            aria-label={collapsed ? '展开侧栏' : '折叠侧栏'}
            onClick={() => onCollapsedChange(!collapsed)}
          >
            {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          </button>
        </div>

        <div className="module-rail-body">
          {groups.map((g) => {
            /* ⭐ 2026-11-19 批次 UX-v2 (设计 IA-1 / P0-2):
               **单条目组不渲染组标题** —— 此前「编排」组标题下面压着一个
               也叫「编排」的条目 (文案取的是 g.title), 是纯噪音。
               ⇒ 静态单条目组只出条目; 带动态列表的组(会话/文档/工位)
               保留标题 (它们是**分组**, 不是一条入口)。 */
            const singleItem = !g.list && g.canvas?.length === 1
            return (
              <RailGroup key={g.id} title={g.title} collapsed={railCollapsed} hideTitle={singleItem}>
                {g.list === 'conversations' && (
                  /* ⭐ 2026-11-19 批次 UX-v3 (设计 P0-3): 折叠态**不渲染**
                     会话列表本体 —— 64px 的栏塞不下「新建会话」块按钮与搜索框
                     ⇒ 折叠态只留一枚图标按钮 (aria-label = 组标题),
                     点它把左栏展开回去。 */
                  <ConversationRailGroup
                    collapsed={railCollapsed}
                    groupTitle={g.title}
                    onExpand={() => onCollapsedChange(false)}
                  />
                )}
                {g.list === 'documents' && <DocumentRailGroup collapsed={railCollapsed} />}
                {g.list === 'stations' && (
                  <StationRailGroup
                    view={view}
                    activeEmployeeId={activeEmployeeId}
                    collapsed={railCollapsed}
                    onNavigate={onNavigate}
                    onOpenEmployee={onOpenEmployee}
                  />
                )}
                {g.canvas?.map((v) => {
                  /* ⚠️ JSX 不接受 `<VIEWS[v].icon />` (计算属性不是 JSX 成员表达式)
                     ⇒ 先取出组件类型再渲染。 */
                  const Icon = VIEWS[v].icon
                  return (
                    <RailItem
                      key={v}
                      /* ⭐ 条目文案取**注册表** (VIEWS[v].label), 不再取组标题 ——
                         文案的唯一出处是 views.ts (单一真相源)。
                         ⚠️ 不能用 VIEWS[v].title: 那是「任务编排 · Supervisor
                         多智能体」这种长标题, 在 260px 左栏里会截成「任务编排 · Sup…」。 */
                      label={VIEWS[v].label}
                      icon={<Icon />}
                      active={view === v}
                      collapsed={railCollapsed}
                      onClick={() => onNavigate(v)}
                      testId={`rail-view-${v}`}
                    />
                  )
                })}
              </RailGroup>
            )
          })}
        </div>

        {/* ---------- 底部设置区 (两模块共享) ---------- */}
        <div className="module-rail-foot">
          <RailItem
            /* ⭐⭐ 2026-11-19 批次 UX-v3 (PRD F-11): 抽屉目的地的**名字**
               只有一个出处 (views.ts::DRAWER_LABELS) —— 左栏、对话工具条、
               抽屉标题三处都读它 ⇒ 同一个东西不会再有三个名字。
               (此前: 左栏「全局配置」/ 工具条「检索配置」/ 抽屉「全局配置」) */
            label={DRAWER_LABELS['retrieval-config']}
            icon={<ToolOutlined />}
            collapsed={railCollapsed}
            onClick={() => openDrawer('retrieval-config')}
            testId="rail-settings-config"
          />
          <RailItem
            label="拓展"
            icon={<ApiOutlined />}
            collapsed={railCollapsed}
            onClick={() => onNavigate('extensions')}
            testId="rail-settings-extensions"
          />
          {canSee('admin', user?.permissions) && (
            <RailItem
              label="管理"
              icon={<SettingOutlined />}
              collapsed={railCollapsed}
              onClick={() => onNavigate('admin')}
              testId="rail-settings-admin"
            />
          )}
        </div>
      </Sider>
    </>
  )
}
