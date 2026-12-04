/**
 * ================================================================
 * stores/profile.ts — 领域展示文案（空态欢迎语 + 快捷推荐词）
 * ================================================================
 *
 * 为什么不放进 chatStore:
 *   这些文案**不是会话状态**。它们随部署恒定（单域单部署 ⇒ 进程生命周期内
 *   不变）, 切会话、重发、停止都与之无关。塞进 chatStore 会让人误以为
 *   它该被 resetTransient 之类的东西清掉。
 *
 * ⭐ 失败语义（D6）: 取不到就**保持未加载态**, 不回退任何本地文案。
 *   前端一旦写了兜底常量, 就等于把刚消灭的第二真相源又请回来 —— 而且
 *   后端换域后, 那个兜底会继续用旧领域的话术, 接口却一切正常。
 *   界面上少一块引导, 比说错话好得多。
 */
import { create } from 'zustand'

import { fetchProfile, type ProfileSuggestion, type ProfileWelcome } from '../api/profile'

interface ProfileState {
  /** null = 尚未取到（未加载 或 加载失败, 两者对 UI 是同一种表现） */
  welcome: ProfileWelcome | null
  suggestions: ProfileSuggestion[]
  /** 是否已成功取到过一次。失败时保持 false。 */
  loaded: boolean
  fetchProfile: () => Promise<void>
}

export const useProfileStore = create<ProfileState>((set) => ({
  welcome: null,
  suggestions: [],
  loaded: false,

  fetchProfile: async () => {
    try {
      const data = await fetchProfile()
      set({
        welcome: data.welcome,
        suggestions: data.suggestions ?? [],
        loaded: true,
      })
    } catch {
      // 静默失败: 保持未加载态, 由 UI 决定"什么都不渲染"。
      // 刻意不弹 toast —— 用户此刻仍可正常手打提问, 一个错误条只会
      // 让人以为整套系统坏了。
      set({ welcome: null, suggestions: [], loaded: false })
    }
  },
}))
