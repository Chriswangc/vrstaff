/**
 * stores/weknora.ts — WeKnora 外部知识库 Zustand store
 *
 * 管理三视图（侧栏 WeKnora 状态卡 + KB 列表 + 搜索预览）的状态
 */

import { create } from 'zustand'
import {
  getWeknoraStatus,
  listKnowledgeBases,
  searchWeknora,
  type WeknoraStatus,
  type WeknoraKB,
  type WeknoraSearchResult,
} from '../api/weknora'

interface WeknoraState {
  status: WeknoraStatus | null
  kbList: WeknoraKB[]
  searchResults: WeknoraSearchResult[]
  searchQuery: string
  statusLoading: boolean
  kbLoading: boolean
  searchLoading: boolean

  loadStatus: () => Promise<void>
  loadKBs: () => Promise<void>
  search: (query: string) => Promise<void>
  clearSearch: () => void
}

export const useWeknoraStore = create<WeknoraState>((set, get) => ({
  status: null,
  kbList: [],
  searchResults: [],
  searchQuery: '',
  statusLoading: false,
  kbLoading: false,
  searchLoading: false,

  loadStatus: async () => {
    set({ statusLoading: true })
    try {
      const status = await getWeknoraStatus()
      set({ status })
    } catch (e) {
      set({
        status: {
          enabled: false, available: false,
          base_url: '', kb_count: null,
          error: (e as Error).message,
        },
      })
    } finally {
      set({ statusLoading: false })
    }
  },

  loadKBs: async () => {
    set({ kbLoading: true })
    try {
      const data = await listKnowledgeBases()
      set({ kbList: data.kbs ?? [], searchResults: [], searchQuery: '' })
    } catch {
      set({ kbList: [] })
    } finally {
      set({ kbLoading: false })
    }
  },

  search: async (query) => {
    set({ searchLoading: true, searchQuery: query })
    try {
      const results = await searchWeknora(query)
      set({ searchResults: results })
    } catch {
      set({ searchResults: [] })
    } finally {
      set({ searchLoading: false })
    }
  },

  clearSearch: () => {
    set({ searchResults: [], searchQuery: '' })
  },
}))
