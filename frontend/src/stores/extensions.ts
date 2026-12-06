/**
 * stores/extensions.ts — 拓展清单状态管理（**只读**）
 *
 * ⭐ 切片 2 · 2d：写接口（新建 / 修改 / 删除）已下线 ⇒ store 里
 *   **只**剩「拉清单」与「探活」两件事。
 *   要改绑定 ⇒ 改领域包的清单一行再重启（决策 49 原话）。
 */
import { create } from 'zustand'
import {
  listExtensions,
  testExtension,
  type ExtensionItem,
  type ExtensionTestResult,
} from '../api/extensions'

interface ExtensionsState {
  extensions: ExtensionItem[]
  loading: boolean
  error: string | null

  load: () => Promise<void>
  test: (id: string) => Promise<ExtensionTestResult>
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

  test: async (id: string) => {
    const res = await testExtension(id)
    // ⚠️ 必须重新拉列表: 「检测」会把探活结论写回后端的 status,
    //   不刷新的话状态列还停在旧值 —— 用户点了"检测"却看不到任何变化,
    //   于是以为"测了也没用", 于是再也不点了。
    await get().load()
    return res
  },
}))
