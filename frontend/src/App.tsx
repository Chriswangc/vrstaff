/**
 * App.tsx — 登录态门卫与路由入口
 *
 * URL 是当前页面的唯一真相源：未登录去 `/login?redirect=…`，已登录访问登录页回跳，
 * 其余路径交给 AppLayout + AppRoutes。全部 hook 都在登录早返回之前注册。
 */

import { useEffect } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import LoginPage from './components/LoginPage'
import AppLayout from './layouts/AppLayout'
import AppRoutes from './router/routes'
import { loginPath, postLoginTarget } from './router/guards'
import { setUnauthorizedHandler, clearTokens } from './api/client'
import { useAuthStore } from './stores/auth'
import { useConversationStore } from './stores/conversation'
import { useProfileStore } from './stores/profile'

export default function App() {
  const location = useLocation()
  const user = useAuthStore((s) => s.user)
  const mustChangePassword = useAuthStore((s) => s.mustChangePassword)

  useEffect(() => {
    useAuthStore.getState().initFromStorage()
  }, [])

  useEffect(() => {
    void useAuthStore.getState().refreshUser()
  }, [])

  useEffect(() => {
    if (!user) return
    setUnauthorizedHandler(() => {
      console.warn('[VRstaff] 401 — token 失效, 清除并回到登录页')
      clearTokens()
      localStorage.removeItem('vrstaff_user')
      useAuthStore.setState({ user: null, mustChangePassword: false })
    })
  }, [user])

  useEffect(() => {
    if (user && !mustChangePassword) {
      useConversationStore.getState().loadFromServer()
      void useProfileStore.getState().fetchProfile()
    }
  }, [user, mustChangePassword])

  if (!user || mustChangePassword) {
    if (location.pathname === '/login') return <LoginPage />
    return <Navigate to={loginPath(`${location.pathname}${location.search}`)} replace />
  }

  if (location.pathname === '/login') {
    return <Navigate to={postLoginTarget(location.search)} replace />
  }

  return (
    <AppLayout>
      <AppRoutes />
    </AppLayout>
  )
}
