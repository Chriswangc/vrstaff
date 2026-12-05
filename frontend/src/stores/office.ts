/**
 * ============================================================
 * stores/office.ts — 虚拟办公室的数据与轮询
 * ============================================================
 *
 * ⭐ 为什么**另起一个 store** 而不是挂在 stores/workforce.ts 里:
 *   workforce 持有的是"名册 / 任务台 / 审批中心共享的那一份任务上下文"
 *   (它自己的头注释解释过为什么这三块要共享一份: 批完之后任务状态变了,
 *    审批列表必须跟着变, 否则用户会重复批)。
 *   办公室的数据**不是**那份上下文:
 *   · 它有自己的端点(/api/office), 不复用 /api/employees
 *   · 它有自己的刷新节奏(10s), 与名册的 30s 无关
 *   · 它多出一个"详情"概念(抽屉), 与 workforce 的 selectedTaskId 无关
 *   硬塞进去会让 workforce 变成"什么都放"的抽屉, 而抽屉里最容易出的事
 *   就是两个视图各自改同一份状态、互相覆盖。
 *
 * ⭐⭐ 轮询的两个纪律:
 *   1. **单一计时器**: startPolling 幂等 —— 重复调用不会建第二个 interval。
 *      否则视图被反复挂载就会堆出 N 个定时器, 请求量翻 N 倍。
 *   2. **丢弃过期响应**: 10s 间隔下, 慢响应可能后到。若不比对序号,
 *      一个 8 秒前发出的请求会把 2 秒前拿到的**新**状态覆盖成**旧**状态 ——
 *      界面上表现为"员工的状态倒着跳回去"。这比不轮询还糟。
 */

import { create } from 'zustand'
import {
  listOffice,
  getOfficeEmployee,
  type OfficeEmployee,
  type OfficeEmployeeDetail,
} from '../api/office'
import { isMigrationError, type MigrationInfo } from '../api/client'

/** 轮询间隔(ms)。⭐ 10s: 30s 的节拍下动画基本感知不到。 */
export const OFFICE_POLL_INTERVAL_MS = 10_000

interface OfficeState {
  employees: OfficeEmployee[]
  loading: boolean
  /**
   * ⭐ 概览的错误。**失败 ≠ 全员空闲** ——
   *   有 error 时界面必须显式报错, 绝不渲染成"全员空闲"。
   */
  error: string | null
  /**
   * ⭐ **迁移态**（切片 1 停用闸门，决策 71）。
   *
   * 办公室端点在切片 1 被停用（503 + 迁移标记）⇒ 这不是「故障」，
   * 也不是「全员空闲」⇒ 必须显式摆出「正在升级」，让界面说真话。
   *
   * ⚠️ 与 `error` **分开**：迁移态不是错误（不该弹红色错误框），
   *   故障也不是迁移（真故障必须照旧报错）⇒ 两者不能共用一个槽位。
   */
  migration: MigrationInfo | null
  /** 后端是否把上游判据说成不可信(degraded) */
  degraded: boolean
  lastUpdatedAt: string | null

  selectedEmployeeId: string | null
  detail: OfficeEmployeeDetail | null
  loadingDetail: boolean
  detailError: string | null

  loadOverview: () => Promise<void>
  selectEmployee: (employeeId: string | null) => Promise<void>
  startPolling: () => void
  stopPolling: () => void
}

// ⭐ 模块级计数器: 每次请求领一个号, 只有**最新**那个号的响应才允许落地。
// ⚠️⚠️ 概览与详情必须用**各自独立**的计数器 —— 共用一个的话, 10s 的概览轮询
//   会把正在飞的详情请求判成"过期"而丢弃, 于是抽屉永远转不出来。
//   (两个请求打的是不同端点, 谁也覆盖不了谁。)
let overviewSeq = 0
let detailSeq = 0
// ⭐ 计时器 id 放模块级 —— startPolling 幂等的前提是"能看见上一次那个"。
let pollTimer: ReturnType<typeof setInterval> | null = null

export const useOfficeStore = create<OfficeState>((set, get) => ({
  employees: [],
  loading: false,
  error: null,
  migration: null,
  degraded: false,
  lastUpdatedAt: null,
  selectedEmployeeId: null,
  detail: null,
  loadingDetail: false,
  detailError: null,

  loadOverview: async () => {
    const seq = ++overviewSeq
    // ⚠️ 只在**首屏**点亮 loading。每一轮轮询都置 true 会让整个卡阵
    //   每 10 秒闪一次骨架 —— 那不是"正在加载", 是"界面在抽搐"。
    const firstLoad = get().employees.length === 0
    if (firstLoad) set({ loading: true })
    try {
      const res = await listOffice()
      // ⭐ 过期响应直接丢弃 —— 不 set 任何东西。
      if (seq !== overviewSeq) return
      set({
        employees: res.employees,
        degraded: res.degraded,
        error: null,
        migration: null,
        loading: false,
        lastUpdatedAt: new Date().toISOString(),
      })
    } catch (e: any) {
      if (seq !== overviewSeq) return
      // ⚠️ 失败时**保留**上一次的数据(可能还是对的), 但把 error 摆出来。
      //   界面上"数据旧了"与"取不到"是两件事, 后者必须被看见。
      // ⭐ 迁移态(切片 1 停用)不是故障 ⇒ 单独一个槽位, 不占用 error。
      if (isMigrationError(e)) {
        set({ migration: e.info, error: null, loading: false })
        return
      }
      set({ error: e?.message ?? String(e), loading: false })
    }
  },

  selectEmployee: async (employeeId) => {
    if (!employeeId) {
      set({ selectedEmployeeId: null, detail: null, detailError: null, loadingDetail: false })
      return
    }
    const seq = ++detailSeq
    // ⭐⭐⭐ 8-W: 切到**另一个人**时, 必须先把上一个人的详情清掉。
    //   抽屉是**非模态**的(办公室画布仍可点) ⇒ 用户点另一个工位时,
    //   若不清, 抽屉里继续显示**上一个人的**姓名/岗位/状态/动作流水,
    //   而且**连 loading 都没有**(detail 非空 ⇒ 不转圈)
    //   ⇒ 用户看到的是"张冠李戴" —— 一个关于**别人**的答案。
    //   ⇒ 清掉 ⇒ 抽屉转圈 ⇒ "正在取"与"取到的"不再混为一谈。
    //   ⚠️ 只在**真的换了人**时清 —— 点同一个人不该闪一下骨架。
    const switched = get().selectedEmployeeId !== employeeId
    set({
      selectedEmployeeId: employeeId,
      loadingDetail: true,
      detailError: null,
      ...(switched ? { detail: null } : {}),
    })
    try {
      const detail = await getOfficeEmployee(employeeId)
      // ⭐ 抽屉竞态: 快速切换员工时, 先发的请求可能后到。
      //   不校验 employee_id 的话, A 的数据会顶着 B 的标题显示出来。
      if (seq !== detailSeq) return
      // ⭐ 返回的不是我要的那个人 ⇒ 丢弃, 但**必须把 loading 收掉**:
      //   只 return 的话 loadingDetail 永远停在 true ⇒ 抽屉转个不停,
      //   而"转个不停"既不像"没这个人"也不像"出错"(2026-10-23 修)。
      //   ⚠️ 这条分支是**防御性**的(后端保证返回的就是请求的那个人),
      //   但正因为罕见, 它的后果才最容易被忽略 —— 少一行 set 就是
      //   "界面永远在转", 而用户看不到任何提示。
      if (detail.employee_id !== employeeId) {
        set({ loadingDetail: false })
        return
      }
      set({ detail, loadingDetail: false })
    } catch (e: any) {
      if (seq !== detailSeq) return
      // ⚠️ 详情失败**不渲染成空列表** —— 空列表会被读成"这个人没动作"
      set({ detailError: e?.message ?? String(e), loadingDetail: false, detail: null })
    }
  },

  startPolling: () => {
    // ⭐ 幂等: 已经在轮询就不再建一个。
    if (pollTimer !== null) return
    void get().loadOverview()
    pollTimer = setInterval(() => {
      void get().loadOverview()
    }, OFFICE_POLL_INTERVAL_MS)
  },

  stopPolling: () => {
    if (pollTimer === null) return
    clearInterval(pollTimer)
    pollTimer = null
  },
}))
