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
 * ⭐ 样式层的归属:
 *   本组件的排版规则全部住在 styles/shell.css 的 .shell-* 类里 ——
 *   这里是**纯结构**, 不写内联样式, 也不写色值(色值一律 token)。
 *   改视觉只改 shell.css 一处。
 *
 * Props:
 *   - view / onViewChange: 当前视图
 *   - activeEmployeeId / onEmployeeSelect: 当前员工 (高亮 + 侧栏点击直接进工作台)
 *   - collapsed / onCollapsedChange
 */

import { useEffect } from 'react'
import { Layout, Button, Space, Tooltip } from 'antd'
import {
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useAuthStore } from '../stores/auth'
import { useWorkforceStore } from '../stores/workforce'
import { useNavigationStore } from '../stores/navigation'
import { EmployeeAvatar } from './EmployeeAvatar'
import { BrandGlyph } from './BrandMark'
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
      className="shell-sider"
    >
      {/* 品牌 + 折叠按钮 (高度与 TopBar 对齐, 读 --topbar-height 保持一条基线) */}
      <div className={`shell-sider-head${collapsed ? ' shell-sider-head--collapsed' : ''}`}>
        {!collapsed ? (
          <Space size={10}>
            {/* V 字品牌标记 — 唯一出处 BrandMark.tsx (原先这里有两份复制) */}
            <BrandGlyph size={26} />
            <span className="shell-brand">VRstaff</span>
          </Space>
        ) : (
          <Tooltip title="VRstaff" placement="right">
            <BrandGlyph size={26} />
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
      <div className="shell-sider-body">
        {GROUP_ORDER.map((group, gi) => {
          const groupViews = visible.filter((v) => VIEWS[v].group === group)
          // 员工组要额外渲染 5 个员工本体, 所以只要有名册数据就不为空
          const hasEmployees = group === 'employees' && employees.length > 0
          if (groupViews.length === 0 && !hasEmployees) return null

          return (
            <div key={group}>
              {gi > 0 && <div className="shell-group-divider" />}
              {!collapsed && (
                <div
                  // ⚠️ testid 与同文件的 nav-${view} / nav-employee-${id} 同一套约定。
                  //   分组标题之前没有钩子, 于是"侧栏三区分组齐全"这条断言只能靠
                  //   getByText —— 而「管理」既是分组标题又是 nav-admin 的行标题,
                  //   strict mode 直接判失败(两处都合理, 错的是选择器写得太宽)。
                  data-testid={`nav-group-${group}`}
                  className="shell-group-title"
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

/** 单个导航行 —— 选中态用弱品牌底 + 左侧指示条, 不用彩色底 (避免与状态色撞车) */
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
  const cls = [
    'shell-nav-row',
    collapsed ? 'shell-nav-row--collapsed' : '',
    active ? 'shell-nav-row--active' : '',
  ]
    .filter(Boolean)
    .join(' ')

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
      className={cls}
    >
      {avatar ?? icon}
      {!collapsed && <span className="shell-nav-row-label">{label}</span>}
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
