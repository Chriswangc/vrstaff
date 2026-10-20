/**
 * stores/extensions.ts — 扩展源状态管理
 */
import { create } from 'zustand'
import {
  listExtensions,
  createExtension,
  updateExtension,
  deleteExtension,
  testExtension,
  type ExtensionItem,
  type ExtensionTestResult,
} from '../api/extensions'

interface ExtensionsState {
  extensions: ExtensionItem[]
  loading: boolean
  error: string | null

  load: () => Promise<void>
  create: (data: Parameters<typeof createExtension>[0]) => Promise<ExtensionItem>
  update: (id: string, patch: Parameters<typeof updateExtension>[1]) => Promise<void>
  remove: (id: string) => Promise<void>
  test: (id: string, query?: string) => Promise<ExtensionTestResult>
}

export const useExtensionsStore = create<ExtensionsState>((set, get) => ({
  extensions: [],
  loading: false,
  error: null,

  load: async () => {
    set({ loading: true, error: null })
    try {
      const res = await listExtensions()
      set({ extensions: res.extensions, loading: false })
    } catch (e: any) {
      set({ loading: false, error: e.message })
    }
  },

  create: async (data) => {
    const res = await createExtension(data)
    await get().load()
    return res as any
  },

  update: async (id, patch) => {
    await updateExtension(id, patch)
    await get().load()
  },

  remove: async (id) => {
    await deleteExtension(id)
    await get().load()
  },

  test: async (id, query = 'test query') => {
    const res = await testExtension(id, query)
    // ⚠️ 必须重新拉列表: 「测试」会把探活结论写回后端的 status,
    //   不刷新的话状态列还停在旧值 —— 用户点了"测试"却看不到任何变化,
    //   于是以为"测了也没用", 于是再也不点了。
    await get().load()
    return res
  },
}))
