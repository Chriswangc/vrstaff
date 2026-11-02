/**
 * ============================================================
 * UserMenu.tsx — 右上角当前用户菜单 (2026-10 样式重构)
 * ============================================================
 *
 * 为什么从侧栏底部搬到顶栏右上角:
 *   侧栏的分区语义是「会话 / 文档 / 工位 / 编排 / 审批 / 观测」, 登录人不是这些
 *   分区里的任何一类对象 —— 挂在底部只是"没地方放"。操作系统级惯例
 *   (GitHub / Linear / Vercel)都是身份在右上角: 与视图操作按钮同属
 *   "会话层", 和内容导航分离。
 *   ⚠️ 2026-10-29 双模块 IA 重塑: 顶栏已瘦身为**品牌条** (只有品牌位 + 用户菜单),
 *     所以它现在挂在 TopNav 的右上角 —— 位置语义没变, 只是宿主组件换了。
 *
 * 触发器用 <button> 而不是 <Space>: AntD Dropdown 的 trigger 需要一个
 * 可聚焦元素, button 自带键盘可达(Enter/Space 展开), Space 做不到。
 */

import { Avatar, Dropdown, Tag } from 'antd'
import { LogoutOutlined } from '@ant-design/icons'
import { useAuthStore, roleLabel } from '../stores/auth'

/** 展示用缩写: 拉丁名取前两位大写, 中文名取首字 */
function initialsOf(username: string): string {
  return /^[a-zA-Z]/.test(username)
    ? username.slice(0, 2).toUpperCase()
    : username.slice(0, 1)
}

/**
 * ⭐⭐ 8-O: 角色徽标改显示**所有**角色, 且用后端下发的显示名。
 *
 * 原来是一张写死的 ROLE_TAGS(admin / editor / viewer):
 *   · 自定义角色的用户**一个徽标都看不到** ⇒ 看起来像"没有角色";
 *   · 而且"显示哪个徽标"靠的是角色名的**优先级**(admin 盖掉 editor) ——
 *     多角色用户只能看到一个, 第二个角色就此消失。
 * ⇒ 现在按 user.roles 逐个渲染, 文案取 role_labels(后端 roles.name)。
 */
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
              <div className="umenu-box umenu-box--p-4px-0">
                <div
                  className="umenu-text umenu-text--c-primary-fw-600-fs-text-md"
                >
                  {user.username}
                </div>
                <div className="umenu-block umenu-block--mt-4-d-flex-g-4">
                  {(user.roles ?? []).map((r) => (
                    <Tag
                      key={r}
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
                      {roleLabel(user, r)}
                    </Tag>
                  ))}
                  {(user.roles ?? []).length === 0 && (
                    <span className="umenu-text umenu-text--fs-xs-c-muted">未声明角色</span>
                  )}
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
          className="umenu-block-maw umenu-block-maw--maw-120-ov-hidden-tov-ellipsis-ws-nowrap"
        >
          {user.username}
        </span>
      </button>
    </Dropdown>
  )
}
