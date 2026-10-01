/**
 * LeftNav.tsx — 左侧导航栏 (企业仪表盘风)
 *
 * 结构:
 *   - 顶部: 品牌 + 折叠按钮
 *   - 中间: AntD Menu (4 个视图导航)
 *   - 底部: 用户信息 + 主题切换 + 登出
 *
 * Props:
 *   - view: 当前视图 (App.tsx 同步)
 *   - onViewChange: 切换视图回调
 *   - collapsed: 是否折叠
 *   - onCollapsedChange: 折叠状态变化回调
 */

import { Layout, Menu, Button, Dropdown, Avatar, Space, Tag, Tooltip } from 'antd'
import {
  MessageOutlined,
  FolderOutlined,
  ApartmentOutlined,
  ApiOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  SunOutlined,
  MoonOutlined,
  LogoutOutlined,
  UserOutlined,
  SettingOutlined,
  DashboardOutlined,
  RobotOutlined,
} from '@ant-design/icons'
import { useThemeStore } from '../stores/theme'
import { useAuthStore } from '../stores/auth'

const { Sider } = Layout

export type View =
  | 'chat'
  | 'docs'
  | 'graph'
  | 'extensions'
  | 'admin'
  | 'dashboard'
  | 'workforce'

interface LeftNavProps {
  view: View
  onViewChange: (v: View) => void
  collapsed: boolean
  onCollapsedChange: (c: boolean) => void
}

const NAV_ITEMS = [
  { key: 'dashboard' as View, icon: <DashboardOutlined />, label: '首页大盘' },
  { key: 'chat' as View, icon: <MessageOutlined />, label: '对话' },
  // 数字员工工作台放在"对话"之后、知识库之前: 它的主入口是派单, 而派单
  // 是员工体系里最高频的动作, 不该埋在"拓展"那种配置型页签里。
  { key: 'workforce' as View, icon: <RobotOutlined />, label: '员工工作台' },
  { key: 'docs' as View, icon: <FolderOutlined />, label: '知识库' },
  { key: 'graph' as View, icon: <ApartmentOutlined />, label: '图谱' },
  { key: 'extensions' as View, icon: <ApiOutlined />, label: '拓展' },
]

const ADMIN_NAV_ITEM = { key: 'admin' as View, icon: <SettingOutlined />, label: '管理' }

export default function LeftNav({ view, onViewChange, collapsed, onCollapsedChange }: LeftNavProps) {
  const themeMode = useThemeStore((s) => s.mode)
  const toggleTheme = useThemeStore((s) => s.toggle)
  const user = useAuthStore((s) => s.user)
  const logout = useAuthStore((s) => s.logout)

  const isDark = themeMode === 'dark'

  return (
    <Sider
      // ⚠️ width/collapsedWidth 是 AntD Sider 的 **props**, 不是 style ——
      //   读不到 CSS var。这两个值必须与 tokens.css 的
      //   --sider-width (240) / --sider-collapsed (64) 保持一致:
      //   改宽度要**两边同时改**, 单改 token 不会有任何效果。
      width={240}
      collapsedWidth={64}
      collapsed={collapsed}
      collapsible
      trigger={null}
      style={{
        borderRight: '1px solid var(--border-default)',
        overflow: 'hidden',
        height: '100vh',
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
        }}
      >
        {!collapsed ? (
          <Space size={10}>
            {/* V 字几何品牌标记 (单色, 16px 可识别, 替代蓝方块+VR文字) */}
            <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect width="28" height="28" rx="6" fill="var(--brand)" />
              <path d="M8 7 L8 21 L14 16 L20 21 L20 7" stroke="white" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span style={{ fontWeight: 600, fontSize: 14, color: 'var(--text-primary)', letterSpacing: '-0.01em' }}>
              VRstaff
            </span>
          </Space>
        ) : (
          <Tooltip title="VRstaff" placement="right">
            <svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect width="28" height="28" rx="6" fill="var(--brand)" />
              <path d="M8 7 L8 21 L14 16 L20 21 L20 7" stroke="white" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </Tooltip>
        )}
        <Button
          type="text"
          size="small"
          icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          onClick={() => onCollapsedChange(!collapsed)}
        />
      </div>

      {/* 主导航菜单 */}
      <Menu
        mode="inline"
        selectedKeys={[view]}
        onClick={(e) => onViewChange(e.key as View)}
        items={[
          ...NAV_ITEMS.map((item) => ({
            key: item.key,
            icon: item.icon,
            label: item.label,
          })),
          ...(user?.roles?.includes('admin') ? [{
            key: ADMIN_NAV_ITEM.key,
            icon: ADMIN_NAV_ITEM.icon,
            label: ADMIN_NAV_ITEM.label,
          }] : []),
        ]}
        style={{ borderRight: 0, paddingTop: 8 }}
      />

      {/* 底部: 主题切换 + 用户 */}
      <div
        style={{
          position: 'absolute',
          bottom: 0,
          left: 0,
          right: 0,
          padding: collapsed ? '8px' : '12px 16px',
          borderTop: '1px solid var(--border-subtle)',
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
        }}
      >
        {/* 主题切换 */}
        <Button
          type="text"
          block
          icon={isDark ? <SunOutlined /> : <MoonOutlined />}
          onClick={toggleTheme}
          style={{ justifyContent: collapsed ? 'center' : 'flex-start' }}
        >
          {!collapsed && (isDark ? '浅色主题' : '深色主题')}
        </Button>

        {/* 用户信息 + 登出 */}
        {!collapsed && user && (
          <Dropdown
            menu={{
              items: [
                {
                  key: 'logout',
                  icon: <LogoutOutlined />,
                  label: '登出',
                  danger: true,
                  onClick: () => logout(),
                },
              ],
            }}
            placement="topRight"
            trigger={['click']}
          >
            <Space size={8} style={{ cursor: 'pointer', padding: '4px 0' }}>
              <Avatar size={28} icon={<UserOutlined />} style={{ background: 'var(--brand)' }} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    color: 'var(--text-primary)',
                    fontSize: 13,
                    fontWeight: 500,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {user.username}
                </div>
                <Space size={4} style={{ marginTop: 2 }}>
                  {user.roles.includes('admin') && (
                    <Tag color="blue" style={{ fontSize: 10, lineHeight: '14px', padding: '0 4px', margin: 0 }}>
                      admin
                    </Tag>
                  )}
                  {user.roles.includes('editor') && (
                    <Tag style={{ fontSize: 10, lineHeight: '14px', padding: '0 4px', margin: 0 }}>
                      editor
                    </Tag>
                  )}
                  {user.roles.includes('viewer') && !user.roles.includes('admin') && !user.roles.includes('editor') && (
                    <Tag style={{ fontSize: 10, lineHeight: '14px', padding: '0 4px', margin: 0 }}>
                      viewer
                    </Tag>
                  )}
                </Space>
              </div>
            </Space>
          </Dropdown>
        )}
        {collapsed && user && (
          <Avatar
            size={32}
            icon={<UserOutlined />}
            style={{ background: 'var(--brand)', cursor: 'pointer' }}
            onClick={() => logout()}
          />
        )}
      </div>
    </Sider>
  )
}
