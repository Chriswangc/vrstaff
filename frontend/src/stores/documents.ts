/**
 * stores/documents.ts — 文档导入状态管理（Zustand）
 */

import { create } from 'zustand'
import {
  getDocuments,
  uploadDocument,
  deleteDocument as apiDelete,
  type ImportedDocument,
} from '../api/documents'

interface DocumentsState {
  documents: ImportedDocument[]
  uploading: boolean
  loading: boolean
  error: string | null
  lastResult: any | null

  fetchDocuments: () => Promise<void>
  upload: (file: File) => Promise<void>
  remove: (id: string) => Promise<void>
}

export const useDocumentsStore = create<DocumentsState>((set, get) => ({
  documents: [],
  uploading: false,
  loading: false,
  error: null,
  lastResult: null,

  fetchDocuments: async () => {
    set({ loading: true, error: null })
    try {
      const data = await getDocuments()
      set({ documents: data.documents ?? [] })
    } catch (e: any) {
      set({ error: e.message })
    } finally {
      set({ loading: false })
    }
  },

  upload: async (file) => {
    set({ uploading: true, error: null, lastResult: null })
    try {
      const result = await uploadDocument(file)
      set({ lastResult: result })
      // 上传成功后刷新列表
      await get().fetchDocuments()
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
}))