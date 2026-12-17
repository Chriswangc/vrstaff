/**
 * ============================================================
 * shell/ModuleRail.tsx — 应用左栏 (工业运维工作台 · 单模块)
 * ============================================================
 *
 * ┌ 会话 (会话列表) ─────────────────────────────────────────┐
 * │ 运行: 对话 / 任务台 / 审批中心                             │
 * │ 资产: 设备台账                                             │
 * │ 知识: 文档列表 / 知识图谱                                  │
 * │ 语义: 本体契约 / 对齐复核 / 机理规则 / AO 初稿导入          │
 * │ 系统: 审计与观测                                           │
 * │ ── 底部 ── 设置                                           │
 * └──────────────────────────────────────────────────────────┘
 *
 * ⭐ 2026-12-16 S5: 双模块切换器（知识库 / 虚拟员工）随虚拟员工模块退役；
 *   分组与条目仍只从 views.ts 读取（单一真相源）。
 *   `docs` / `graph` 是抽屉型视图：左栏点开 = 右侧抽屉，画布不动。
 */

import { Layout } from 'antd'
import { MenuFoldOutlined, MenuUnfoldOutlined, SettingOutlined } from '@ant-design/icons'
import { RailGroup, RailItem } from './RailGroup'
import ConversationRailGroup from './ConversationRailGroup'
import DocumentRailGroup from './DocumentRailGroup'
import {
  SIDER_WIDTH,
  SIDER_COLLAPSED,
  VIEWS,
  isSettingsArea,
  railGroupsOf,
  type View,
} from '../views'

const { Sider } = Layout

interface Props {
  view: View
  collapsed: boolean
  onCollapsedChange: (c: boolean) => void
  onNavigate: (v: View) => void
  /**
   * ⭐ 窄屏 (<768px) 时左栏不再是常驻 260px, 而是**覆盖层抽屉**
   *   (fixed, 画布占满 100vw)。
   */
  overlay?: boolean
  /** 覆盖层当前是否展开 (关着时滑出视口左侧) */
  overlayOpen?: boolean
  /** 点遮罩收起覆盖层 */
  onOverlayClose?: () => void
}

export default function ModuleRail({
  view,
  collapsed,
  onCollapsedChange,
  onNavigate,
  overlay = false,
  overlayOpen = false,
  onOverlayClose,
}: Props) {
  const groups = railGroupsOf('ops')
  // ⭐ 沉浸式会话区: 带会话列表的左栏由本容器承担滚动 (见 shell.css)。
  const hasConversationList = groups.some((g) => g.list === 'conversations')

  /* ⭐ 覆盖层形态下**永远是展开的**: 覆盖层按需唤出, 折叠态 64px 装不下列表。
     ⚠️ 这个状态必须**一路传到底** (不只是 Sider 自己) —— 否则会出现
     "Sider 是 260px 宽, 里面却是 64px 图标态"的半截状态。 */
  const railCollapsed = collapsed && !overlay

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
          <span className="module-rail-brand">运维工作台</span>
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
            /* ⭐ 单条目组不渲染组标题 —— 静态单条目组只出条目;
               带动态列表的组(会话/知识)保留标题 (它是**分组**, 不是一条入口)。 */
            const singleItem = !g.list && g.canvas?.length === 1
            return (
              <RailGroup key={g.id} title={g.title} collapsed={railCollapsed} hideTitle={singleItem}>
                {g.list === 'conversations' && (
                  <ConversationRailGroup
                    collapsed={railCollapsed}
                    groupTitle={g.title}
                    onExpand={() => onCollapsedChange(false)}
                    onOpened={() => onNavigate('chat')}
                  />
                )}
                {g.list === 'documents' && <DocumentRailGroup collapsed={railCollapsed} />}
                {g.canvas?.map((v) => {
                  /* ⚠️ JSX 不接受 `<VIEWS[v].icon />` (计算属性不是 JSX 成员表达式)
                     ⇒ 先取出组件类型再渲染。 */
                  const Icon = VIEWS[v].icon
                  return (
                    <RailItem
                      key={v}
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

        {/* ---------- 底部唯一设置入口 ---------- */}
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
