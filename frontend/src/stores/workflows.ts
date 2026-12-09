/**
 * ============================================================
 * stores/workflows.ts — 自定义工作流定义的状态层
 * ============================================================
 *
 * ⭐ 为什么单独一个 store（而不是塞进 workforce store）:
 *   工作流**定义**是一等资源（自己的权限码 workflow:manage），
 *   任务只是引用它 ⇒ 两条生命周期分开，状态也分开。
 *
 * ⭐⭐ 「取不到」与「没有」是两件事:
 *   本 store 只存**错误**与**列表**，相位判定交给共享层
 *   `fetchPhase()`（见 components/fetchState.ts）⇒ 界面不许自己判空。
 */

import { create } from 'zustand'
import { isForbiddenError } from '../api/client'
import {
  createWorkflow,
  deleteWorkflow,
  listWorkflows,
  setWorkflowActive,
  updateWorkflow,
  type WorkflowInput,
  type WorkflowItem,
} from '../api/workflows'

interface WorkflowState {
  workflows: WorkflowItem[]
  loading: boolean
  /** 加载失败的原文（null = 没失败）—— 界面据此说「取不到」 */
  error: string | null
  /** 写操作进行中（按钮禁用 + 防重复提交） */
  saving: boolean
  load: () => Promise<void>
  create: (data: WorkflowInput) => Promise<WorkflowItem>
  update: (workflowId: string, data: WorkflowInput) => Promise<WorkflowItem>
  setActive: (workflowId: string, active: boolean) => Promise<void>
  remove: (workflowId: string) => Promise<void>
}

export const useWorkflowsStore = create<WorkflowState>((set, get) => ({
  workflows: [],
  loading: false,
  error: null,
  saving: false,

  load: async () => {
    set({ loading: true })
    try {
      const res = await listWorkflows()
      set({ workflows: res.workflows || [], loading: false, error: null })
    } catch (e: any) {
      // ⭐ 取不到就**留空列表 + 记错误** ⇒ 界面走 fetchPhase ⇒ 说「取不到」，
      //   不会把接口故障说成「还没有工作流」。
      set({
        workflows: [],
        loading: false,
        error: isForbiddenError(e) ? '没有查看工作流的权限' : e?.message || '工作流列表取不到',
      })
    }
  },

  create: async (data) => {
    set({ saving: true })
    try {
      const created = await createWorkflow(data)
      await get().load()
      return created
    } finally {
      set({ saving: false })
    }
  },

  update: async (workflowId, data) => {
    set({ saving: true })
    try {
      const updated = await updateWorkflow(workflowId, data)
      await get().load()
      return updated
    } finally {
      set({ saving: false })
    }
  },

  setActive: async (workflowId, active) => {
    set({ saving: true })
    try {
      await setWorkflowActive(workflowId, active)
      await get().load()
    } finally {
      set({ saving: false })
    }
  },

  remove: async (workflowId) => {
    set({ saving: true })
    try {
      await deleteWorkflow(workflowId)
      await get().load()
    } finally {
      set({ saving: false })
    }
  },
}))
