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
import { SIDER_WIDTH, SIDER_COLLAPSED, canSee, railGroupsOf, type Module, type View } from '../views'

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
}: Props) {
  const employees = useWorkforceStore((s) => s.employees)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)
  const openDrawer = useDrawerStore((s) => s.open)
  const user = useAuthStore((s) => s.user)
  const groups = railGroupsOf(module)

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
    <Sider
      width={SIDER_WIDTH}
      collapsedWidth={SIDER_COLLAPSED}
      collapsed={collapsed}
      collapsible
      trigger={null}
      className="module-rail"
      data-testid="module-rail"
    >
      <div className="module-rail-head">
        <ModuleSwitch module={module} collapsed={collapsed} onModuleChange={onModuleChange} />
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
        {groups.map((g) => (
          <RailGroup key={g.id} title={g.title} collapsed={collapsed}>
            {g.list === 'conversations' && <ConversationRailGroup />}
            {g.list === 'documents' && <DocumentRailGroup collapsed={collapsed} />}
            {g.list === 'stations' && (
              <StationRailGroup
                view={view}
                activeEmployeeId={activeEmployeeId}
                collapsed={collapsed}
                onNavigate={onNavigate}
                onOpenEmployee={onOpenEmployee}
              />
            )}
            {g.canvas?.map((v) => (
              <RailItem
                key={v}
                label={g.title}
                active={view === v}
                collapsed={collapsed}
                onClick={() => onNavigate(v)}
                testId={`rail-view-${v}`}
              />
            ))}
          </RailGroup>
        ))}
      </div>

      {/* ---------- 底部设置区 (两模块共享) ---------- */}
      <div className="module-rail-foot">
        <RailItem
          label="全局配置"
          icon={<ToolOutlined />}
          collapsed={collapsed}
          onClick={() => openDrawer('retrieval-config')}
          testId="rail-settings-config"
        />
        <RailItem
          label="拓展"
          icon={<ApiOutlined />}
          collapsed={collapsed}
          onClick={() => onNavigate('extensions')}
          testId="rail-settings-extensions"
        />
        {canSee('admin', user?.permissions) && (
          <RailItem
            label="管理"
            icon={<SettingOutlined />}
            collapsed={collapsed}
            onClick={() => onNavigate('admin')}
            testId="rail-settings-admin"
          />
        )}
      </div>
    </Sider>
  )
}
