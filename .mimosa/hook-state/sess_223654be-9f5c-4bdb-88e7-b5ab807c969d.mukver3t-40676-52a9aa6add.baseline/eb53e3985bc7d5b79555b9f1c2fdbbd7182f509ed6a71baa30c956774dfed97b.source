/**
 * stores/theme.ts — 亮/暗主题状态管理
 */
import { create } from 'zustand'

export type ThemeMode = 'light' | 'dark'

interface ThemeState {
  mode: ThemeMode
  toggle: () => void
  setMode: (mode: ThemeMode) => void
}

const STORAGE_KEY = 'vrstaff_theme'

function readStoredMode(): ThemeMode {
  if (typeof window === 'undefined') return 'light'
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored === 'dark' || stored === 'light') return stored
  return 'light'
}

function applyMode(mode: ThemeMode) {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = mode
}

export const useThemeStore = create<ThemeState>((set, get) => ({
  mode: readStoredMode(),

  toggle: () => {
    const next: ThemeMode = get().mode === 'light' ? 'dark' : 'light'
    localStorage.setItem(STORAGE_KEY, next)
    applyMode(next)
    set({ mode: next })
  },

  setMode: (mode) => {
    localStorage.setItem(STORAGE_KEY, mode)
    applyMode(mode)
    set({ mode })
  },
}))

/** 应用启动时根据 store 同步一次 data-theme (避免首屏闪烁) */
if (typeof window !== 'undefined') {
  applyMode(readStoredMode())
}
