/**
 * stores/documents.ts — 文档导入状态管理（Zustand + 进度轮询）
 *
 * 异步导入模型:
 *   upload() 秒回（后端起线程跑流水线）
 *   → 前端每 2 秒轮询列表，直到没有 processing 状态的文档
 *   → 进度/阶段实时反映在 documents[i].progress / stage
 */

import { create } from 'zustand'
import {
  getDocuments,
  uploadDocument,
  deleteDocument as apiDelete,
} from '../api/documents'
import type { ImportedDocument } from '../api/documents'

interface DocumentsState {
  documents: ImportedDocument[]
  uploading: boolean
  loading: boolean
  error: string | null
  lastResult: any | null

  fetchDocuments: () => Promise<void>
  upload: (file: File) => Promise<void>
  remove: (id: string) => Promise<void>
  startPolling: () => void
  stopPolling: () => void
}

// 轮询句柄（模块级，多组件共享一个轮询）
let pollTimer: ReturnType<typeof setInterval> | null = null

/**
 * 启动进度轮询(幂等)。
 *
 * ⚠️ 不只由 upload() 触发: `fetchDocuments()` 一旦看到 status==='processing'
 *   也会启动它 —— 否则"刷新页面后再进知识库"这条路径上轮询永远不会开始,
 *   列表会停在旧快照上(见 fetchDocuments 里的缺陷注释)。
 *   组件/页面也可以直接用它(见 frontend/tests/documentsPolling.test.ts)。
 */
export function startPolling(): void {
  useDocumentsStore.getState().startPolling()
}

export const useDocumentsStore = create<DocumentsState>((set, get) => ({
  documents: [],
  uploading: false,
  loading: false,
  error: null,
  lastResult: null,

  fetchDocuments: async () => {
    set({ loading: true })
    try {
      const data = await getDocuments()
      set({ documents: data.documents ?? [], error: null })
      // ⭐⭐ 看到 processing 就必须开始轮询 —— 不能只在 upload() 里启动一次。
      //   真实缺陷 (2026-10-19 浏览器级回归抓到): pollTimer 是**模块级**的,
      //   而原来唯一的启动点是 upload()。于是:
      //     上传 → 刷新页面 / 关掉标签页 / 换浏览器会话再进知识库
      //       → 新上下文里 pollTimer 是 null, 没有任何东西去启动轮询
      //       → 列表永远停在那一次 fetch 的快照上
      //   表现: 后端早已把文档导入完成(status=ok), 界面却一直显示"导入中",
      //   而 DocumentManager 下方还写着"后台导入进行中, 此页面可离开,
      //   完成后列表自动更新" —— **这句承诺兑现不了**。连带后果: 删除按钮按
      //   status==='processing' 禁用, 于是一个其实已经导入完的文档, 用户看着它
      //   "永远导不完", 而且**删不掉**, 只能靠顶部"刷新列表"手工绕开。
      //   触发点写在只有一条路径能走到的位置上 = 自动化只在被触发时才生效。
      //
      //   放在 fetchDocuments 里而不是组件 useEffect, 是因为它覆盖**所有**入口
      //   (进视图 / 手动刷新 / 上传后刷新), 且可以被单测直接覆盖。
      if ((data.documents ?? []).some((d) => d.status === 'processing')) {
        get().startPolling()
      }
    } catch (e: any) {
      set({ error: e.message })
    } finally {
      set({ loading: false })
    }
  },

  upload: async (file) => {
    set({ uploading: true, error: null })
    try {
      // 秒回（后端异步导入）
      await uploadDocument(file)
      set({ lastResult: { started: true, name: file.name } })
      await get().fetchDocuments()
      get().startPolling()
    } catch (e: any) {
      set({ error: e.message })
      throw e
    } finally {
      set({ uploading: false })
    }
  },

  remove: async (id) => {
    try {
      await apiDelete(id)
      set((state) => ({
        documents: state.documents.filter((d) => d.id !== id),
      }))
    } catch (e: any) {
      set({ error: e.message })
      // ⭐ 2026-12-16 评审修复: 失败必须**抛给调用方** —— 此前吞掉异常,
      //   documentActions 的 onOk 会在 403/409/500 时照样弹「已删除」成功提示
      //   (文档实际还在列表与库里)。
      throw e
    }
  },

  startPolling: () => {
    if (pollTimer) return // 已在轮询
    pollTimer = setInterval(async () => {
      const { fetchDocuments, documents, stopPolling } = get()
      await fetchDocuments()
      const stillProcessing = get().documents.some((d) => d.status === 'processing')
      if (!stillProcessing) {
        stopPolling()
        // 全部完成后标记，触发完成通知
        const finished = get().documents.find(
          (d) => d.status === 'ok' || d.status === 'partial' || d.status === 'error'
        )
        if (documents.length > 0) set({ lastResult: { completed: true } })
      }
    }, 2000)
  },

  stopPolling: () => {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  },
}))