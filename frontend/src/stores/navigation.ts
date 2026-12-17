/**
 * ============================================================
 * stores/navigation.ts — 跨视图跳转通道
 * ============================================================
 *
 * 为什么需要它:
 *   `view` 是 App.tsx 里的 useState, 之前只有左栏能改。左导航在 ChatWindow
 *   外面, 所以 ChatWindow 内部的"引用来源"点击**没有任何办法**切到知识库视图
 *   —— 缺的不是按钮, 而是一条跨组件的通路。
 *
 * 为什么不直接用 window.location / 事件:
 *   事件 (CustomEvent) 能跑通, 但类型是 string, payload 无校验。
 *   这里用显式 store, 跳转目标可被测试断言, 也不必清理监听器。
 *
 * ⭐ 高亮定位的两段式:
 *   App 收到 jump 请求后先 setView('docs'), 而 DocumentManager 是**下一帧**
 *   才挂载的。所以不能直接调 DocumentManager 的方法 —— 只能把"要高亮哪一行"
 *   存成 pending 状态, 由 DocumentManager 挂载时自己消费。
 *   这也是为什么这里同时有 pendingDocId / consumePendingDoc 两个字段。
 *
 * ⭐ 2026-12-16 S5: 员工工作台随虚拟员工模块退役 ⇒ 删除 pendingEmployeeId /
 *   jumpToEmployee / consumeEmployee (只进不出的通道留着只会误导读代码的人)。
 */

import { create } from 'zustand'
import type { View } from '../views'

interface NavigationState {
  /** 请求切换视图 (由 App 订阅并 setView) */
  pendingView: View | null
  /** 请求打开知识库里的**某一份文档** (由 App 消费, 决定抽屉开总表还是单文档)。 */
  pendingDocId: string | null
  /** 请求对话**带一个问题自动发送** (与 pendingView 是同一次跳转的两半)。 */
  pendingQuestion: string | null

  /** 从对话里跳转: 切视图 + 定位到某一份文档 (一次原子操作) */
  jumpToDocument: (docId: string, view?: View) => void
  /** 仅切视图 */
  jumpToView: (view: View) => void
  /** 去对话并自动发一个问题 (一次原子操作: 视图 + 问题) */
  jumpToChatWithQuestion: (question: string) => void
  /** App 消费: 取走文档 id 并清空 (由它算出抽屉载荷) */
  consumePendingDoc: () => string | null
  /** 切视图后清掉视图请求 (避免重复触发) */
  consumeView: () => void
  /** ChatWindow(autoSendPending) 挂载后调用: 取走待发送问题并清空 */
  consumeQuestion: () => string | null
}

export const useNavigationStore = create<NavigationState>((set, get) => ({
  pendingView: null,
  pendingDocId: null,
  pendingQuestion: null,

  jumpToDocument: (docId, view = 'docs') => set({ pendingView: view, pendingDocId: docId }),

  jumpToView: (view) => set({ pendingView: view }),

  jumpToChatWithQuestion: (question) =>
    set({ pendingView: 'chat', pendingQuestion: question }),

  consumePendingDoc: () => {
    const id = get().pendingDocId
    // ⚠️ 取走即清空: 否则离开知识库再回来会再次滚动并高亮同一行。
    if (id) set({ pendingDocId: null })
    return id
  },

  consumeView: () => set({ pendingView: null }),

  consumeQuestion: () => {
    const q = get().pendingQuestion
    // ⚠️ 同上款纪律: 取走即清空, 否则 ChatWindow 每次重挂都会重发同一问。
    if (q) set({ pendingQuestion: null })
    return q
  },
}))
