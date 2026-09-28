/**
 * stores/auth.ts — 认证状态管理
 * 对应规约: specs/auth-permissions-spec.md 第 5.1 节
 */
import { create } from 'zustand'
import {
  login as apiLogin,
  logout as apiLogout,
  changePassword as apiChangePassword,
  clearTokens,
  getAccessToken,
  setTokens,
} from '../api/client'

export interface UserInfo {
  id: string
  username: string
  team_id?: string | null
  roles: string[]
}

interface AuthState {
  user: UserInfo | null
  mustChangePassword: boolean
  loading: boolean
  error: string | null
  // actions
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
  changePassword: (oldPwd: string, newPwd: string) => Promise<void>
  clearError: () => void
  initFromStorage: () => void
}

const USER_KEY = 'vrstaff_user'

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  mustChangePassword: false,
  loading: false,
  error: null,

  async login(username, password) {
    set({ loading: true, error: null })
    try {
      const data = await apiLogin(username, password)
      setTokens(data.access_token, data.refresh_token)
      const user: UserInfo = data.user
      localStorage.setItem(USER_KEY, JSON.stringify(user))
      set({
        user,
        mustChangePassword: !!data.must_change_password,
        loading: false,
        error: null,
      })
    } catch (e: any) {
      set({ loading: false, error: e.message || '登录失败' })
      throw e
    }
  },

  async logout() {
    await apiLogout()
    localStorage.removeItem(USER_KEY)
    set({ user: null, mustChangePassword: false })
  },

  async changePassword(oldPwd, newPwd) {
    await apiChangePassword(oldPwd, newPwd)
    set({ mustChangePassword: false })
  },

  clearError() {
    set({ error: null })
  },

  initFromStorage() {
    if (!getAccessToken()) return
    try {
      const raw = localStorage.getItem(USER_KEY)
      if (raw) {
        const user = JSON.parse(raw) as UserInfo
        set({ user })
      }
    } catch {
      clearTokens()
      localStorage.removeItem(USER_KEY)
    }
  },
}))
