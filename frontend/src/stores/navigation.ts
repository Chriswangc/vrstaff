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
 *   事件 (CustomEvent) 能跑通, 但类型是 string, payload 无校验。
 *   这里用显式 store, 跳转目标可被测试断言, 也不必清理监听器。
 *   (注: 曾经被拿来当反例的 `dashboard:refresh` 已随 TopBar 删除而清空 ——
 *    它只有监听方、没有派发方, 是个只进不出的通道, 留着只会误导读代码的人。)
 *
 * ⭐ 高亮定位的两段式:
 *   App 收到 jump 请求后先 setView('docs'), 而 DocumentManager 是**下一帧**
 *   才挂载的。所以不能直接调 DocumentManager 的方法 —— 只能把"要高亮哪一行"
 *   存成 pending 状态, 由 DocumentManager 挂载时自己消费。
 *   这也是为什么这里同时有 pendingDocId / consumePendingDoc 两个字段。
 *
 * ⭐ "定位"与"立刻看"其实是**同一件事** (2026-10-31 批次 8-W 实测修正):
 *   此前这里有**两条**通道 —— pendingDocId (定位到那一行) 与
 *   openPreviewAfterJump (直接打开预览弹窗), 文件头写着"引用来源面板两者都要"。
 *   但实测: App 的 navigate() 会**先**把 pendingDocId 取走 (它要靠这个 id
 *   决定抽屉开"总表"还是"某一份文档"), 于是 DocumentManager 挂载时
 *   pendingDocId 已经是 null ⇒ 那边的"定位 + 开预览"两个 effect **从不执行**。
 *   ⇒ openPreviewAfterJump 于是成了**只写不读**的通道: ChatWindow 写它,
 *     没有任何人读它, 它永久停在 true。
 *   ⇒ 8-W 把这条通道**删掉** (只进不出的通道留着只会误导读代码的人),
 *     并让**真正生效**的那条路径成为唯一路径:
 *       pendingDocId → App → drawerPayload.docId → DocumentDetailPanel(内联预览)
 *     即"点引用来源 = 立刻看到那一份文档", 而不是"先落到总表再自己找"。
 */

import { create } from 'zustand'
import type { View } from '../views'

interface NavigationState {
  /** 请求切换视图 (由 App 订阅并 setView) */
  pendingView: View | null
  /**
   * 请求打开知识库里的**某一份文档** (由 App 消费, 决定抽屉开总表还是单文档)。
   *
   * ⭐ 8-W: 消费方是 **App**, 不是 DocumentManager ——
   *   App 拿它算出 drawerPayload.docId, 抽屉据此渲染 DocumentDetailPanel
   *   (内联预览那份文档)。所以它是"抽屉开哪一份"的**唯一**真相源。
   */
  pendingDocId: string | null
  /**
   * 请求打开某个员工的工作台 (由 App 消费)。
   *
   * ⭐ 与 pendingView 的关系: 两者是**同一次跳转的两半**。
   *   jumpToEmployee 同时写 pendingView='workspace' 与 pendingEmployeeId,
   *   App 一次性消费。分开写会让"切了视图但员工没带上"或反之成为可能。
   */
  pendingEmployeeId: string | null

  /**
   * ⭐ 请求主管对话**带一个问题自动发送** (2026-10-26, 主管首页)。
   * 与 pendingView 是**同一次跳转的两半**(同 pendingEmployeeId 的纪律):
   * jumpToChatWithQuestion 一次写 pendingView='chat' + pendingQuestion;
   * chat 视图的 ChatWindow(autoSendPending) 挂载后 consumeQuestion 取走
   * 并发送。分开写会让"切了视图但问题没带上"成为可能。
   */
  pendingQuestion: string | null

  /** 从对话里跳转: 切视图 + 定位到某一份文档 (一次原子操作) */
  jumpToDocument: (docId: string, view?: View) => void
  /** 仅切视图 */
  jumpToView: (view: View) => void
  /** 打开某员工的工作台 (一次原子操作: 视图 + 员工) */
  jumpToEmployee: (employeeId: string) => void
  /** 去主管对话并自动发一个问题 (一次原子操作: 视图 + 问题) */
  jumpToChatWithQuestion: (question: string) => void
  /** App 消费: 取走文档 id 并清空 (由它算出抽屉载荷) */
  consumePendingDoc: () => string | null
  /** 切视图后清掉视图请求 (避免重复触发) */
  consumeView: () => void
  /** App 消费: 取走员工 id 并清空 */
  consumeEmployee: () => string | null
  /** ChatWindow(autoSendPending) 挂载后调用: 取走待发送问题并清空 */
  consumeQuestion: () => string | null
}

export const useNavigationStore = create<NavigationState>((set, get) => ({
  pendingView: null,
  pendingDocId: null,
  pendingEmployeeId: null,
  pendingQuestion: null,

  jumpToDocument: (docId, view = 'docs') => set({ pendingView: view, pendingDocId: docId }),

  jumpToView: (view) => set({ pendingView: view }),

  jumpToEmployee: (employeeId) =>
    set({ pendingView: 'workspace', pendingEmployeeId: employeeId }),

  jumpToChatWithQuestion: (question) =>
    set({ pendingView: 'chat', pendingQuestion: question }),

  consumePendingDoc: () => {
    const id = get().pendingDocId
    // ⚠️ 取走即清空: 否则离开知识库再回来会再次滚动并高亮同一行,
    //   用户以为跳转坏了。
    if (id) set({ pendingDocId: null })
    return id
  },

  consumeView: () => set({ pendingView: null }),

  consumeEmployee: () => {
    const id = get().pendingEmployeeId
    // ⚠️ 同 consumePendingDoc: 取走即清空, 否则离开再回来会重复跳转。
    if (id) set({ pendingEmployeeId: null })
    return id
  },

  consumeQuestion: () => {
    const q = get().pendingQuestion
    // ⚠️ 同上款纪律: 取走即清空, 否则 ChatWindow 每次重挂都会重发同一问。
    if (q) set({ pendingQuestion: null })
    return q
  },
}))
