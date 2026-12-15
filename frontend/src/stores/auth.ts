/**
 * stores/auth.ts — 认证状态管理
 * 对应规约: specs/auth-permissions-spec.md 第 5.1 节
 *
 * ⭐⭐ 2026-10-30 批次 8-O: 角色与权限快照的**口径**与**新鲜度**。
 *
 * ① 口径: 前端的能力判断必须按**权限码**, 不能按角色名。
 *    角色的形态有两种 —— 系统角色是短名(admin/editor/viewer),
 *    自定义角色是 role id(role_<hex12>)。按角色名判 ⇒ 自定义角色
 *    一个能力都判不出来, 而后端是放行的 ⇒ 界面显示的权限与实际生效的脱节。
 *    后端每个请求现查 user_roles + role_permissions (app/api/deps.py),
 *    所以**后端的口径就是权限码**, 前端必须跟它对齐。
 *
 * ② 新鲜度: 登录时把 user 写进 localStorage 就**冻结**了, 而后端每次现查
 *    ⇒ 管理员改了角色后, 后端立刻生效、界面要重新登录才看得到。
 *    ⇒ refreshUser() 走 GET /api/auth/me 现查, 让"刷新页面"就够。
 */
import { create } from 'zustand'
import {
  login as apiLogin,
  logout as apiLogout,
  changePassword as apiChangePassword,
  currentUser as apiCurrentUser,
  clearTokens,
  getAccessToken,
  setTokens,
} from '../api/client'

export interface UserInfo {
  id: string
  username: string
  team_id?: string | null
  /** 角色引用: 系统角色是短名, 自定义角色是 role id。**只用于展示**。 */
  roles: string[]
  /**
   * ⭐ 权限码 (后端下发)。能力判断按它。
   * 缺省空数组 ⇒ 一个能力都判不出来 ⇒ 界面上什么都不出现(而不是猜)。
   */
  permissions?: string[]
  /**
   * ⭐ 角色引用 → 显示名。键与 roles 数组**逐字一致**。
   * 自定义角色的显示名来自后端 roles.name —— 免得界面上摆一串 role_<hex12>。
   */
  role_labels?: Record<string, string>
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
  /** ⭐ 现查当前用户 (角色/权限/显示名), 覆盖本地快照。 */
  refreshUser: () => Promise<void>
}

const USER_KEY = 'vrstaff_user'
// ⭐ 2026-12-16 评审修复: 「首次登录强制改密」标志必须**落盘** ——
//   此前它只活在内存, 刷新页面 (initFromStorage) 后回到 false ⇒
//   App 的 `if (!user || mustChangePassword) return <LoginPage />` 直接被绕过,
//   按 F5 就能带着初始密码进主界面 (后端也不拦这个标志)。
const MUST_CHANGE_KEY = 'vrstaff_must_change_password'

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
      localStorage.setItem(MUST_CHANGE_KEY, data.must_change_password ? '1' : '0')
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
    localStorage.removeItem(MUST_CHANGE_KEY)
    set({ user: null, mustChangePassword: false })
  },

  async changePassword(oldPwd, newPwd) {
    await apiChangePassword(oldPwd, newPwd)
    localStorage.removeItem(MUST_CHANGE_KEY)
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
        set({
          user,
          mustChangePassword: localStorage.getItem(MUST_CHANGE_KEY) === '1',
        })
      }
    } catch {
      clearTokens()
      localStorage.removeItem(USER_KEY)
      localStorage.removeItem(MUST_CHANGE_KEY)
    }
  },

  async refreshUser() {
    if (!getAccessToken()) return
    try {
      const me = await apiCurrentUser()
      localStorage.setItem(USER_KEY, JSON.stringify(me))
      set({ user: me })
    } catch {
      // ⚠️ 拉不到就**保持原样**, 不清空 user。
      //   清空会把"取不到"演成"没登录"(用户被踢出界面)——
      //   那正是 8-O 要修的"算不出来 vs 算出来是没有"同族病。
      //   快照里的旧角色至少是真的(可能是过期, 但不是假的)。
    }
  },
}))

/**
 * ⭐ 这个用户有没有某个权限码。
 *
 * 为什么不是"有没有某个角色": 后端按**权限码**判(见 app/rbac.py),
 * 角色只是权限的来源。自定义角色的 roles 里是 role_<hex12>,
 * 按角色名判 ⇒ 一个能力都判不出来 ⇒ 界面与实际生效的权限脱节。
 */
export function hasPermission(
  user: UserInfo | null | undefined,
  code: string,
): boolean {
  return !!user?.permissions?.includes(code)
}

/**
 * 角色的**显示名**。解析不出来时回落到引用本身 ——
 * 难读但为真; 编一个名字是好读但撒谎(8-N 的规矩)。
 */
export function roleLabel(
  user: UserInfo | null | undefined,
  role: string,
): string {
  return user?.role_labels?.[role] ?? role
}
