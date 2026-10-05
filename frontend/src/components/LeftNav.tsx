/**
 * ============================================================
 * LeftNav.tsx — 左侧导航栏 (Linear 式分区侧栏)
 * ============================================================
 *
 * 结构 (从上到下):
 *   ┌ 品牌标 + 折叠按钮 ────────────────┐
 *   │ 虚拟员工                          │  ← 分区 1
 *   │  ◉ IT 服务台            ●工作中   │     拟人头像, busy 带呼吸点
 *   │  ◉ HR 助理                        │
 *   │  ...                             │
 *   │  任务台 / 审批中心                 │
 *   │ ───────────────────────────────  │  ← 发丝分隔线
 *   │ 知识资产                          │  ← 分区 2
 *   │  概览 / 对话 / 知识库 / 图谱 / 拓展 │
 *   │ ───────────────────────────────  │
 *   │ 管理 (admin 可见)                  │  ← 分区 3
 *   └──────────────────────────────────┘
 *
 * 当前登录用户不在这里 —— 侧栏的分区语义(虚拟员工/知识资产/管理)装不下
 * "登录人"这个对象, 它的席位在 TopBar 右上角 (components/UserMenu.tsx)。
 *
 * ⭐ 员工组为什么放最上面:
 *   员工是一等对象。把它放在"管理"那种配置型区之前, 等于声明
 *   "这个产品的主语是人(员工), 知识库只是他们的工具"。
 *
 * Props:
 *   - view / onViewChange: 当前视图
 *   - activeEmployeeId / onEmployeeSelect: 当前员工 (高亮 + 侧栏点击直接进工作台)
 *   - collapsed / onCollapsedChange
 */

import { useEffect } from 'react'
import { Layout, Button, Space, Tooltip, Divider } from 'antd'
import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useAuthStore } from '../stores/auth'
import { useWorkforceStore } from '../stores/workforce'
import { useNavigationStore } from '../stores/navigation'
import { EmployeeAvatar } from './EmployeeAvatar'
import { VIEWS, GROUP_LABELS, SIDER_WIDTH, SIDER_COLLAPSED, canSee, type View } from '../views'

const { Sider } = Layout

interface LeftNavProps {
  view: View
  onViewChange: (v: View) => void
  activeEmployeeId: string | null
  onEmployeeSelect: (employeeId: string) => void
  collapsed: boolean
  onCollapsedChange: (c: boolean) => void
}

const GROUP_ORDER = ['employees', 'assets', 'admin'] as const

export default function LeftNav({
  view,
  onViewChange,
  activeEmployeeId,
  onEmployeeSelect,
  collapsed,
  onCollapsedChange,
}: LeftNavProps) {
  const user = useAuthStore((s) => s.user)
  const employees = useWorkforceStore((s) => s.employees)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)
  const jumpToEmployee = useNavigationStore((s) => s.jumpToEmployee)

  // 侧栏也要显示员工头像, 名册是首屏但侧栏在别的视图时也该有。
  // ⭐ 轻量轮询(30s): 员工状态(busy/idle)由后端按活跃任务实时推导,
  //   不轮询的话侧栏状态灯会停在进入页面那一刻 —— "工作状态动态反馈"
  //   在别的视图里就只剩装饰。名册接口只返回 5 行, 代价可忽略。
  useEffect(() => {
    if (employees.length === 0) void loadRoster()
    const timer = window.setInterval(() => {
      void loadRoster()
    }, 30_000)
    return () => window.clearInterval(timer)
  }, [employees.length, loadRoster])

  const visible = (Object.keys(VIEWS) as View[]).filter(
    (v) => VIEWS[v].inSidebar && canSee(v, user?.roles)
  )

  return (
    <Sider
      // ⚠️ width/collapsedWidth 是 AntD Sider 的 **props**, 不是 style —— 读不到
      //   CSS var。历史上这里和 tokens.css 的 --sider-width 是两份各自为政的
      //   真值, 改宽度要两边同时改。现已统一到 views.ts 的 SIDER_WIDTH。
      width={SIDER_WIDTH}
      collapsedWidth={SIDER_COLLAPSED}
      collapsed={collapsed}
      collapsible
      trigger={null}
      style={{
        borderRight: '1px solid var(--border-default)',
        overflow: 'hidden',
        height: '100dvh',
        background: 'var(--bg-subtle)',
      }}
    >
      {/* 品牌 + 折叠按钮 (高度与 TopBar 对齐, 读 --topbar-height 保持一条基线) */}
      <div
        style={{
          height: 'var(--topbar-height)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: collapsed ? 'center' : 'space-between',
          padding: collapsed ? '0' : '0 12px 0 16px',
          borderBottom: '1px solid var(--border-subtle)',
          flexShrink: 0,
        }}
      >
        {!collapsed ? (
          <Space size={10}>
            {/* V 字几何品牌标记: 单色描边, 与 token 体系同源 (不再用实心品牌色块) */}
            <svg width="26" height="26" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
              <path
                d="M8 7 L8 21 L14 16 L20 21 L20 7"
                stroke="var(--brand-text)"
                strokeWidth="2.4"
                fill="none"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <span
              style={{
                fontFamily: 'var(--font-display)',
                fontWeight: 600,
                fontSize: 14,
                color: 'var(--text-primary)',
                letterSpacing: '-0.01em',
              }}
            >
              VRstaff
            </span>
          </Space>
        ) : (
          <Tooltip title="VRstaff" placement="right">
            <svg width="26" height="26" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
              <path
                d="M8 7 L8 21 L14 16 L20 21 L20 7"
                stroke="var(--brand-text)"
                strokeWidth="2.4"
                fill="none"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </Tooltip>
        )}
        <Button
          type="text"
          size="small"
          icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          onClick={() => onCollapsedChange(!collapsed)}
          aria-label={collapsed ? '展开侧栏' : '折叠侧栏'}
        />
      </div>

      {/* 导航主体: 按分区渲染, 组间用发丝分隔线 */}
      <div style={{ flex: 1, overflowY: 'auto', overflowX: 'hidden', padding: '8px 0 12px' }}>
        {GROUP_ORDER.map((group, gi) => {
          const groupViews = visible.filter((v) => VIEWS[v].group === group)
          // 员工组要额外渲染 5 个员工本体, 所以只要有名册数据就不为空
          const hasEmployees = group === 'employees' && employees.length > 0
          if (groupViews.length === 0 && !hasEmployees) return null

          return (
            <div key={group}>
              {gi > 0 && <Divider style={{ margin: '8px 0', borderColor: 'var(--border-subtle)' }} />}
              {!collapsed && (
                <div
                  style={{
                    padding: '6px 16px 4px',
                    fontSize: 10,
                    letterSpacing: '0.08em',
                    color: 'var(--text-tertiary)',
                    textTransform: 'uppercase',
                  }}
                >
                  {GROUP_LABELS[group]}
                </div>
              )}

              {/* 员工本体: 一等对象, 直接进工作台 */}
              {group === 'employees' &&
                employees.map((e) => {
                  const active = view === 'workspace' && activeEmployeeId === e.employee_id
                  return (
                    <NavRow
                      key={e.employee_id}
                      active={active}
                      collapsed={collapsed}
                      onClick={() => {
                        onEmployeeSelect(e.employee_id)
                        jumpToEmployee(e.employee_id)
                      }}
                      avatar={<EmployeeAvatar employeeId={e.avatar || e.employee_id} size={22} status={e.status} title={e.display_name} />}
                      label={e.display_name}
                      testId={`nav-employee-${e.employee_id}`}
                    />
                  )
                })}

              {/* 该分组下的普通视图条目
                  ⚠️ 图标必须先取成局部变量: JSX 不支持 `<VIEWS[v].icon />`
                     这种成员表达式 —— 解析器会把 VIEWS 当成标签名。 */}
              {groupViews.map((v) => {
                const Icon = VIEWS[v].icon
                return (
                  <NavRow
                    key={v}
                    active={view === v}
                    collapsed={collapsed}
                    onClick={() => onViewChange(v)}
                    icon={<Icon />}
                    label={VIEWS[v].label}
                    testId={`nav-${v}`}
                  />
                )
              })}
            </div>
          )
        })}
      </div>

      {/* 底部不再有用户块: 登录人已迁至 TopBar 右上角 (UserMenu)。
          侧栏底部留白, 分区语义到「管理」为止。 */}
    </Sider>
  )
}

/** 单个导航行 —— 选中态用表面明度 + 左侧指示条, 不用彩色底 (避免与状态色撞车) */
function NavRow({
  active,
  collapsed,
  onClick,
  icon,
  avatar,
  label,
  testId,
}: {
  active: boolean
  collapsed: boolean
  onClick: () => void
  icon?: React.ReactNode
  avatar?: React.ReactNode
  label: string
  testId: string
}) {
  const row = (
    <div
      data-testid={testId}
      role="button"
      tabIndex={0}
      aria-current={active ? 'page' : undefined}
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onClick()
        }
      }}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 'var(--space-2)',
        height: 30,
        padding: collapsed ? '0' : '0 16px',
        justifyContent: collapsed ? 'center' : 'flex-start',
        cursor: 'pointer',
        background: active ? 'var(--bg-hover)' : 'transparent',
        borderLeft: active
          ? '2px solid var(--brand-text)'
          : '2px solid transparent',
        color: active ? 'var(--text-primary)' : 'var(--text-secondary)',
        fontSize: 'var(--text-sm)',
        // min-w-0 + ellipsis: 长员工名不能撑破侧栏
        minWidth: 0,
      }}
      onMouseEnter={(e) => {
        if (!active) e.currentTarget.style.background = 'var(--bg-subtle)'
      }}
      onMouseLeave={(e) => {
        if (!active) e.currentTarget.style.background = 'transparent'
      }}
    >
      {avatar ?? icon}
      {!collapsed && <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{label}</span>}
    </div>
  )

  return collapsed ? (
    <Tooltip title={label} placement="right">
      {row}
    </Tooltip>
  ) : (
    row
  )
}
