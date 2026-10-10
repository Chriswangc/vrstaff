/**
 * ============================================================
 * stores/navigation.ts — 跨视图跳转通道
 * ============================================================
 *
 * 为什么需要它:
 *   `view` 是 App.tsx 里的 useState, 之前只有 LeftNav 能改。左导航在 ChatWindow
 *   外面, 所以 ChatWindow 内部的"引用来源"点击**没有任何办法**切到知识库视图
 *   —— 缺的不是按钮, 而是一条跨组件的通路。
 *
 * 为什么不直接用 window.location / 事件:
 *   事件 (CustomEvent) 能跑通, 但类型是 string, payload 无校验, 且和
 *   DashboardView 已经在用的 dashboard:refresh 混在一起。这里用显式 store,
 *   跳转目标可被测试断言, 也不必清理监听器。
 *
 * ⭐ 高亮定位的两段式:
 *   App 收到 jump 请求后先 setView('docs'), 而 DocumentManager 是**下一帧**
 *   才挂载的。所以不能直接调 DocumentManager 的方法 —— 只能把"要高亮哪一行"
 *   存成 pending 状态, 由 DocumentManager 挂载时自己消费。
 *   这也是为什么这里同时有 pendingDocId / consumePendingDoc 两个字段。
 *
 * ⭐ 预览与高亮是两个独立通道 (2026-09 文档预览):
 *   pendingDocId  → 定位到那一行 (列表可见)
 *   openPreviewAfterJump → 直接打开预览弹窗
 *   前者回答"这份文档在列表的哪", 后者回答"我要立刻看内容"。
 *   引用来源面板两者都要 (跳转 + 立刻看), 知识库内的点击只需要后者。
 */

import { create } from 'zustand'
import type { View } from '../views'

interface NavigationState {
  /** 请求切换视图 (由 App 订阅并 setView) */
  pendingView: View | null
  /** 请求定位到知识库里的某一行文档 (由 DocumentManager 消费) */
  pendingDocId: string | null
  /**
   * 定位后是否直接打开该文档的预览。
   *
   * ⭐ 为什么单独一个字段而不是给 jumpToDocument 加参数:
   *   现有调用方 (ChatWindow 的引用来源) 传的是 `jumpToDocument(docId)`,
   *   行为是"切到知识库并高亮那一行"。从对话里点引用来源, 用户的预期是
   *   **直接看到内容**, 而不是先落到一个要自己找的列表页 —— 所以这里
   *   由发起方显式选择要哪种, 两个字段各自独立, 互不吞。
   */
  openPreviewAfterJump: boolean
  /**
   * 请求打开某个员工的工作台 (由 App 消费)。
   *
   * ⭐ 与 pendingView 的关系: 两者是**同一次跳转的两半**。
   *   jumpToEmployee 同时写 pendingView='workspace' 与 pendingEmployeeId,
   *   App 一次性消费。分开写会让"切了视图但员工没带上"或反之成为可能。
   */
  pendingEmployeeId: string | null

  /** 从对话里跳转: 切视图 + 定位文档 (一次原子操作) */
  jumpToDocument: (docId: string, view?: View, openPreview?: boolean) => void
  /** 仅切视图 */
  jumpToView: (view: View) => void
  /** 打开某员工的工作台 (一次原子操作: 视图 + 员工) */
  jumpToEmployee: (employeeId: string) => void
  /** DocumentManager 挂载后调用: 取走高亮目标并清空 */
  consumePendingDoc: () => string | null
  /** DocumentManager 挂载后调用: 取走"是否开预览"并清空 */
  consumeOpenPreview: () => boolean
  /** 切视图后清掉视图请求 (避免重复触发) */
  consumeView: () => void
  /** App 消费: 取走员工 id 并清空 */
  consumeEmployee: () => string | null
}

export const useNavigationStore = create<NavigationState>((set, get) => ({
  pendingView: null,
  pendingDocId: null,
  openPreviewAfterJump: false,
  pendingEmployeeId: null,

  jumpToDocument: (docId, view = 'docs', openPreview = false) =>
    set({ pendingView: view, pendingDocId: docId, openPreviewAfterJump: openPreview }),

  jumpToView: (view) => set({ pendingView: view }),

  jumpToEmployee: (employeeId) =>
    set({ pendingView: 'workspace', pendingEmployeeId: employeeId }),

  consumePendingDoc: () => {
    const id = get().pendingDocId
    // ⚠️ 取走即清空: 否则离开知识库再回来会再次滚动并高亮同一行,
    //   用户以为跳转坏了。
    if (id) set({ pendingDocId: null })
    return id
  },

  consumeOpenPreview: () => {
    const flag = get().openPreviewAfterJump
    if (flag) set({ openPreviewAfterJump: false })
    return flag
  },

  consumeView: () => set({ pendingView: null }),

  consumeEmployee: () => {
    const id = get().pendingEmployeeId
    // ⚠️ 同 consumePendingDoc: 取走即清空, 否则离开再回来会重复跳转。
    if (id) set({ pendingEmployeeId: null })
    return id
  },
}))
