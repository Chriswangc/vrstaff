/**
 * ============================================================
 * shell/ModuleRail.tsx — 应用左栏 (知识库模式只留标准 RAG + 设置)
 * ============================================================
 *
 * ┌ 知识库模式 (2026-12-15) ─────────────────────────────────┐
 * │ ● 标准 RAG 知识库                                        │
 * │ ── 底部 ── 设置                                          │
 * └──────────────────────────────────────────────────────────┘
 *
 * ⭐⭐ 本轮布局调整:
 *   知识库模式下左栏只保留一个一级页面「标准 RAG 知识库」(chat)；
 *   会话 / 文档 / 图谱 / 本体 / 检索配置 / 虚拟员工 / 系统全部移进
 *   设置页 (components/SettingsPage.tsx)，分组折叠承载。
 *   这里不再渲染模块切换器、分组列表或底部多项设置区 —— 左栏只剩
 *   两个入口，降低导航面噪声。
 *
 * ⭐ 本组件仍是**名册 30s 轮询的唯一挂载点**:
 *   工位列表搬进设置页之后仍然需要定期刷新忙闲状态；左栏常驻挂载，
 *   由它起一个 30s 计时器即可（保持"唯一触发点"这条纪律）。
 */

import { useEffect } from 'react'
import { Layout } from 'antd'
import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MessageOutlined,
  SettingOutlined,
} from '@ant-design/icons'
import { RailGroup, RailItem } from './RailGroup'
import { useWorkforceStore } from '../stores/workforce'
import { SIDER_WIDTH, SIDER_COLLAPSED, VIEWS, isSettingsArea, type View } from '../views'

const { Sider } = Layout

interface Props {
  view: View
  collapsed: boolean
  onCollapsedChange: (c: boolean) => void
  onNavigate: (v: View) => void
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
  view,
  collapsed,
  onCollapsedChange,
  onNavigate,
  overlay = false,
  overlayOpen = false,
  onOverlayClose,
}: Props) {
  const employees = useWorkforceStore((s) => s.employees)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)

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
          <RailGroup title="知识库" collapsed={railCollapsed} hideTitle>
            <RailItem
              label={VIEWS.chat.label}
              icon={<MessageOutlined />}
              active={view === 'chat'}
              collapsed={railCollapsed}
              onClick={() => onNavigate('chat')}
              testId="rail-view-chat"
            />
          </RailGroup>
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
