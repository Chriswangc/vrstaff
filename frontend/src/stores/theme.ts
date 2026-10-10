/**
 * stores/theme.ts — 暗色单主题
 *
 * ⚠️ 本项目已切到**暗色唯一主题** (Linear 风格吸光黑)。
 *    保留这个 store 而不直接删, 是因为 DashboardView 仍用它给图表
 *    选配色档; 主题本身由 tokens.css 的 `:root` 唯一决定。
 *
 *    历史包袱: 这里曾有 light/dark 双态 + localStorage 持久化。
 *    两张 AntD 组件表不对称 (light 9 组 / dark 16 组) 是它最大的维护债,
 *    已随暗色单主题一并移除。**不要**在这里重新引入 light 分支。
 */
import { create } from 'zustand'

/** 暗色单主题下, mode 是常量; 保留该类型是为了让消费方 (图表配色) 零改动。 */
export type ThemeMode = 'dark'

interface ThemeState {
  mode: ThemeMode
}

/**
 * 首屏同步一次 data-theme。
 *
 * ⚠️ 清理历史残留: 旧版本会把 'light' 写进 localStorage 和 DOM 属性。
 *    tokens.css 已无 [data-theme="light"] 分支, 留着它无害但会误导
 *    后续排查 —— 这里主动清掉, 保证 DOM 上只剩 'dark'。
 */
function applyDarkMode() {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = 'dark'
  if (typeof localStorage !== 'undefined') {
    localStorage.removeItem('vrstaff_theme')
  }
}

if (typeof window !== 'undefined') {
  applyDarkMode()
}

export const useThemeStore = create<ThemeState>(() => ({
  mode: 'dark',
}))
