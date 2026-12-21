/**
 * router/PermissionRoute.tsx — 页面级权限守卫
 *
 * 默认按 views.ts 的页面登记判权；`permission` 可覆盖为单个权限码
 * （管理页三个页签各有自己的权限码，见 views.ts::ADMIN_TAB_PERMISSIONS）。
 */

import type { ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuthStore } from '../stores/auth'
import { canSee, type View } from '../views'
import { landingPath } from './guards'

export default function PermissionRoute({
  view,
  permission,
  children,
}: {
  view: View
  permission?: string
  children: ReactNode
}) {
  const permissions = useAuthStore((s) => s.user?.permissions)
  const allowed = permission ? !!permissions?.includes(permission) : canSee(view, permissions)
  if (!allowed) return <Navigate to={landingPath()} replace />
  return children
}
