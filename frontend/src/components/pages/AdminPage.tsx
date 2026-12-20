/**
 * components/pages/AdminPage.tsx — 用户 / 团队 / 角色的整页承载
 *
 * 三个页签各有自己的 URL；切换页签走 history，刷新后仍停在同一页签。
 */

import { Tabs } from 'antd'
import { useLocation, useNavigate } from 'react-router-dom'
import UserManager from '../UserManager'
import TeamManager from '../TeamManager'
import RoleManager from '../RoleManager'
import { ADMIN_TABS, viewPath, type AdminTab } from '../../views'
import { AppPageHeader, PageContainer } from '../ui'

function tabFromPath(pathname: string): AdminTab {
  const segment = pathname.split('/')[2]
  return (ADMIN_TABS as readonly string[]).includes(segment) ? (segment as AdminTab) : 'users'
}

export default function AdminPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const active = tabFromPath(location.pathname)

  return (
    <PageContainer>
      <AppPageHeader
        title="用户与角色"
        description="管理系统账号、团队组织、角色权限与数据范围。每个页签都有独立 URL，刷新后保持当前位置。"
      />
      <Tabs
      className="fe-tabs-page"
      activeKey={active}
      onChange={(key) => navigate(key === 'users' ? viewPath('admin') : `/admin/${key}`)}
      items={[
        { key: 'users', label: '用户管理', children: <UserManager /> },
        { key: 'teams', label: '团队管理', children: <TeamManager /> },
        { key: 'roles', label: '角色权限', children: <RoleManager /> },
      ]}
      />
    </PageContainer>
  )
}
