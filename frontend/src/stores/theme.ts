/**
 * stores/theme.ts — 浅色单主题
 *
 * ⚠️ 本项目只有**浅色唯一主题** (冷灰白纸面)。
 *    保留这个 store 而不直接删, 是因为 DashboardView 仍用它给图表
 *    选配色档; 主题本身由 tokens.css 的 `:root` 唯一决定。
 *
 *    历史包袱: 这里曾有 light/dark 双态 + localStorage 持久化。
 *    两张 AntD 组件表不对称 (light 9 组 / dark 16 组) 是它最大的维护债,
 *    已随单主题一并移除。**不要**在这里重新引入 dark 分支。
 */
import { create } from 'zustand'

/** 浅色单主题下, mode 是常量; 保留该类型是为了让消费方 (图表配色) 零改动。 */
export type ThemeMode = 'light'

interface ThemeState {
  mode: ThemeMode
}

/**
 * 首屏同步一次 data-theme。
 *
 * ⚠️ 清理历史残留: 旧版本会把 'dark' 写进 localStorage 和 DOM 属性。
 *    tokens.css 已无 [data-theme="dark"] 分支, 留着它无害但会误导
 *    后续排查 —— 这里主动清掉, 保证 DOM 上只剩 'light'。
 */
function applyLightMode() {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = 'light'
  if (typeof localStorage !== 'undefined') {
    localStorage.removeItem('vrstaff_theme')
  }
}

if (typeof window !== 'undefined') {
  applyLightMode()
}

export const useThemeStore = create<ThemeState>(() => ({
  mode: 'light',
}))
