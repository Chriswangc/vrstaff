/**
 * ============================================================
 * UserMenu.tsx — 右上角当前用户菜单 (2026-10 样式重构)
 * ============================================================
 *
 * 为什么从侧栏底部搬到 TopBar 右上角:
 *   侧栏的分区语义是「虚拟员工 / 知识资产 / 管理」, 登录人不是这三个
 *   分区里的任何一类对象 —— 挂在底部只是"没地方放"。操作系统级惯例
 *   (GitHub / Linear / Vercel)都是身份在右上角: 与视图操作按钮同属
 *   "会话层", 和内容导航分离。
 *
 * 触发器用 <button> 而不是 <Space>: AntD Dropdown 的 trigger 需要一个
 * 可聚焦元素, button 自带键盘可达(Enter/Space 展开), Space 做不到。
 */

import { Avatar, Dropdown, Tag } from 'antd'
import { LogoutOutlined } from '@ant-design/icons'
import { useAuthStore } from '../stores/auth'

/** 展示用缩写: 拉丁名取前两位大写, 中文名取首字 */
function initialsOf(username: string): string {
  return /^[a-zA-Z]/.test(username)
    ? username.slice(0, 2).toUpperCase()
    : username.slice(0, 1)
}

const ROLE_TAGS: Array<{ role: string; show: (roles: string[]) => boolean }> = [
  { role: 'admin', show: (r) => r.includes('admin') },
  { role: 'editor', show: (r) => r.includes('editor') && !r.includes('admin') },
  { role: 'viewer', show: (r) => r.includes('viewer') && !r.includes('editor') && !r.includes('admin') },
]

export default function UserMenu() {
  const user = useAuthStore((s) => s.user)
  const logout = useAuthStore((s) => s.logout)
  if (!user) return null

  return (
    <Dropdown
      menu={{
        items: [
          {
            key: 'who',
            label: (
              <div style={{ padding: '4px 0' }}>
                <div
                  style={{
                    color: 'var(--text-primary)',
                    fontWeight: 600,
                    fontSize: 'var(--text-md)',
                  }}
                >
                  {user.username}
                </div>
                <div style={{ marginTop: 4, display: 'flex', gap: 4 }}>
                  {ROLE_TAGS.filter((t) => t.show(user.roles)).map((t) => (
                    <Tag
                      key={t.role}
                      style={{
                        fontSize: 'var(--text-xs)',
                        lineHeight: '14px',
                        padding: '0 4px',
                        margin: 0,
                        background: 'transparent',
                        borderColor: 'var(--border-default)',
                        color: 'var(--text-tertiary)',
                      }}
                    >
                      {t.role}
                    </Tag>
                  ))}
                </div>
              </div>
            ),
            disabled: true,
          },
          { type: 'divider' },
          {
            key: 'logout',
            icon: <LogoutOutlined />,
            label: '登出',
            danger: true,
            onClick: () => logout(),
          },
        ],
      }}
      placement="bottomRight"
      trigger={['click']}
    >
      <button type="button" className="user-menu-trigger" aria-label={`账号：${user.username}`}>
        <Avatar
          size={30}
          style={{
            background: 'var(--bg-active)',
            border: '1px solid var(--border-default)',
            color: 'var(--brand-text)',
            fontFamily: 'var(--font-display)',
            fontSize: 'var(--text-sm)',
            fontWeight: 600,
            letterSpacing: '0.02em',
          }}
        >
          {initialsOf(user.username)}
        </Avatar>
        <span
          style={{
            maxWidth: 120,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {user.username}
        </span>
      </button>
    </Dropdown>
  )
}
