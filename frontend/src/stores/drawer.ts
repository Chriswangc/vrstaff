/**
 * ============================================================
 * stores/drawer.ts — 全局抽屉状态 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ⭐ 为什么要有这个 store:
 *   新 IA 的硬规则是「**详情一律走右侧抽屉, 不跳独立页面**」(SPEC R1)。
 *   而抽屉的种类有五: 文档 / 图谱 / 检索配置 / 通知 / 员工详情。
 *   如果每处各开各的 (组件内 useState), 就会出现"两个抽屉同时开着"
 *   "点 A 关掉了 B"这类问题 —— 抽屉状态必须有**唯一**主人。
 *
 * ⭐ 为什么不在 navigation store 里:
 *   navigation store 的职责是「**跨视图跳转请求**」(App 订阅后 setView),
 *   它管的是"要去哪"; 抽屉管的是"在旁边展开什么"。两件事的生命周期不同
 *   (关抽屉不该动 view, 切 view 也不该顺手关抽屉 —— 比如在对话里点引用来源
 *   跳到文档抽屉, 用户可能还想留着对话)。拆成两个 store 是"职责单一"。
 *
 * ⭐ 员工详情抽屉的数据在 office store (那是 /api/office 的数据),
 *   本 store 只管"抽屉开着没、开的是谁"。
 */

import { create } from 'zustand'

/** 抽屉种类。null = 没开抽屉。 */
export type DrawerKind =
  | 'document'        // 文档预览 + 管理 (上传/权限/版本/删除)
  | 'graph'           // 知识图谱 (G6 大画布, 70vw 宽抽屉)
  | 'retrieval-config' // 全局配置 (演示档: 模型服务商/检索权重/权限过滤)
  | 'notification'    // 通知中心 (待审批 / 员工动态 / 流式状态)
  | 'employee'        // 员工详情 (办公室工位点开)
  | 'ontology-detail' // 本体详情 (术语 + 列属性 + SQL 属性)
  | null

export interface DrawerPayload {
  /** document: 要看哪份文档 (缺省 = 文档管理总表) */
  docId?: string
  /** employee: 哪位员工 */
  employeeId?: string
  /** ontology-detail: 哪个术语 */
  ontologyTermId?: string
}

interface DrawerState {
  kind: DrawerKind
  payload: DrawerPayload
  /** 打开抽屉。重复打开同一种抽屉 = 换内容 (不叠抽屉)。 */
  open: (kind: Exclude<DrawerKind, null>, payload?: DrawerPayload) => void
  /** 关闭抽屉并清空载荷 */
  close: () => void
  /** 只换载荷 (抽屉已经开着时用) */
  setPayload: (payload: DrawerPayload) => void
}

export const useDrawerStore = create<DrawerState>((set) => ({
  kind: null,
  payload: {},

  open: (kind, payload = {}) => set({ kind, payload }),
  close: () => set({ kind: null, payload: {} }),
  setPayload: (payload) => set({ payload }),
}))

/** 抽屉宽度表 (SPEC §3.4)。图谱要 70vw —— 窄抽屉塞不下 G6 画布。 */
export const DRAWER_WIDTHS: Record<Exclude<DrawerKind, null>, string> = {
  document: 'min(560px, 100vw)',
  graph: 'min(70vw, 100vw)',
  'retrieval-config': 'min(320px, 100vw)',
  notification: 'min(320px, 100vw)',
  employee: 'min(480px, 100vw)',
  'ontology-detail': 'min(560px, 100vw)',
}
