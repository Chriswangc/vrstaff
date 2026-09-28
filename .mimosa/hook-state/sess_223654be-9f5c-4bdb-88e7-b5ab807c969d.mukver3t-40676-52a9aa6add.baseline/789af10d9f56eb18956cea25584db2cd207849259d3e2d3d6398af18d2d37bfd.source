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