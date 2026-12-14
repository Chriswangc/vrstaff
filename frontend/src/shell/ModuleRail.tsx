/**
 * ============================================================
 * shell/ModuleRail.tsx — 应用左栏 (知识库 / 虚拟员工双模块可切换)
 * ============================================================
 *
 * ┌ 模块切换器 (知识库 / 虚拟员工) ──────────────────────────┐
 * │ 知识库: 会话（对话管理）                                  │
 * │ 虚拟员工: 工位 / 编排 / 审批 / 观测                        │
 * │ ── 底部 ── 设置                                          │
 * └──────────────────────────────────────────────────────────┘
 *
 * ⭐⭐ 2026-12-15 布局调整:
 *   · 「知识库」与「虚拟员工」是**并列的两个大模块**, 左栏顶部
 *     ModuleSwitch 可随时切换 (模块各记各的最后画布)。
 *   · 知识库模式默认主画布是 chat (知识问答)，但左栏**不再出现**
 *     「标准 RAG 知识库」这个导航项/标签；
 *     对话管理回到左栏「会话」分组（原形态：内嵌 Sidebar，
 *     新建 / 搜索 / 历史列表 / 重命名 / 删除）。
 *   · 文档与图谱 / 本体 / 检索配置 / 拓展 / 管理 移进
 *     设置页 (components/SettingsPage.tsx)，分组折叠承载。
 *   · 虚拟员工模块保留自己的导航分组 (工位 / 编排 / 审批 / 观测)。
 *   · 底部统一一枚「设置」入口 (两模块共享)。
 *
 * ⭐ 本组件仍是**名册 30s 轮询的唯一挂载点**:
 *   工位列表随模块切换渲染、并已进入设置页以外的独立模块；
 *   左栏常驻挂载，由它起一个 30s 计时器即可 (保持"唯一触发点"这条纪律)。
 */

import { useEffect } from 'react'
import { Layout } from 'antd'
import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  SettingOutlined,
} from '@ant-design/icons'
import ModuleSwitch from './ModuleSwitch'
import { RailGroup, RailItem } from './RailGroup'
import ConversationRailGroup from './ConversationRailGroup'
import StationRailGroup from './StationRailGroup'
import { useWorkforceStore } from '../stores/workforce'
import {
  SIDER_WIDTH,
  SIDER_COLLAPSED,
  VIEWS,
  isSettingsArea,
  railGroupsOf,
  type Module,
  type View,
} from '../views'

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
  const groups = railGroupsOf(module)
  // ⭐ 2026-12-15 沉浸式会话区: 带会话列表的左栏 (知识库) 由本容器承担滚动,
  //   滚动条隐藏 (见 shell.css `.module-rail-body-immersive`), 但仍可原生滚动。
  const hasConversationList = groups.some((g) => g.list === 'conversations')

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

        <div
          className={
            'module-rail-body' + (hasConversationList ? ' module-rail-body-immersive' : '')
          }
        >
          {groups.map((g) => {
            /* ⭐ 2026-11-19 批次 UX-v2 (设计 IA-1 / P0-2):
               **单条目组不渲染组标题** —— 静态单条目组只出条目;
               带动态列表的组(会话/工位)保留标题 (它是**分组**, 不是一条入口)。 */
            const singleItem = !g.list && g.canvas?.length === 1
            return (
              <RailGroup key={g.id} title={g.title} collapsed={railCollapsed} hideTitle={singleItem}>
                {g.list === 'conversations' && (
                  /* ⭐ 原形态 (master 916d632 同款): 左栏「会话」分组 = 内嵌 Sidebar。
                     折叠态只出一枚图标按钮(aria-label = 组标题), 点它展开左栏。
                     ⚠️ onOpened: 在设置页等非对话画布上点会话/新建会话时切回 chat 画布。 */
                  <ConversationRailGroup
                    collapsed={railCollapsed}
                    groupTitle={g.title}
                    onExpand={() => onCollapsedChange(false)}
                    onOpened={() => onNavigate('chat')}
                  />
                )}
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
                         文案的唯一出处是 views.ts (单一真相源)。 */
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

        {/* ---------- 底部唯一设置入口 (两模块共享) ---------- */}
        <div className="module-rail-foot">
          <RailItem
            label={VIEWS.settings.label}
            icon={<SettingOutlined />}
            active={isSettingsArea(view)}
            collapsed={railCollapsed}
            onClick={() => onNavigate('settings')}
            testId="rail-settings"
          />
        </div>
      </Sider>
    </>
  )
}
