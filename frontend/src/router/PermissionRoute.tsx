/**
 * router/PermissionRoute.tsx — 页面级权限守卫
 */

import type { ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuthStore } from '../stores/auth'
import { canSee, type View } from '../views'
import { landingPath } from './guards'

export default function PermissionRoute({
  view,
  children,
}: {
  view: View
  children: ReactNode
}) {
  const permissions = useAuthStore((s) => s.user?.permissions)
  if (!canSee(view, permissions)) return <Navigate to={landingPath()} replace />
  return children
}
