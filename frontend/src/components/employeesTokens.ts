/**
 * employeesTokens.ts — 员工/图谱/大盘视图的 **canvas 场景**token 读取层
 *
 * ⭐ 职责收窄 (antd-x-restyle-spec D2): 语义色映射 (风险档/任务状态/意图)
 *   已全部收口到 theme/semantic.ts —— 这里不再定义第二份。本文件只剩
 *   canvas 专属的两件事:
 *
 *   1. cssToken(): G6(知识图谱/DAG 画布)与 AntV Charts(大盘)都走 **canvas**,
 *      `fillStyle` **不解析 CSS var()** —— 这是硬约束, 不是疏忽。
 *      但也不能因此把色值抄成第二份: tokens.css 一改, 图谱和大盘就会静默
 *      停留在旧配色。折中: 运行时读 computed style, token 仍是唯一真相源。
 *   2. CHART_ACCENT / CHART_PALETTE: 图表的"品牌色阶"投影。
 *
 *   ⭐⭐ 2026-10-26 双主题改造: 「读一次就够」的前提 (单主题) 已被推翻。
 *     - 模块级常量在切换主题后是**旧主题的色** (canvas 停留在旧配色,
 *       且不报任何错) —— 所以一律改成 **getter / hook**:
 *         getChartPalette() / getChartAccent()  —— 每次调用现读
 *         useChartTheme()                      —— React 组件订阅主题 store,
 *                                                    mode 变化时返回新 memo
 *     - 旧的模块级常量导出已删除 (CHART_PALETTE/CHART_ACCENT):
 *       保留它们 = 给后人留一个"切主题不跟随"的陷阱。消费方只有
 *       DashboardView / GraphView, 已同步改为 hook/getter。
 *
 *   ⭐ 2026-10-29 单主题化: 又回到「读一次就够」—— 但**机制**保留:
 *     getter/hook 仍然现读 computed style (万一将来有第二档, 不用重写一遍),
 *     只是不再需要"订阅主题 store 才知道该重读"这一环。
 *     ⇒ useChartTheme 不再订阅 store, memo 依赖恒为 []。
 *
 *   ⚠️ 语义色消费方请直接 import theme/semantic.ts; 本文件的 re-export
 *      只为 EmployeeActivityBar / EmployeesRoster 的既有引用兜底。
 *   ⚠️ cssToken 的 fallback 一律传 tokens.gen 的值 (theme/tokens.gen.ts),
 *      不要再写字面量 hex —— 那会变成第三份色值定义。
 */

import { useMemo } from 'react'
import { tokens } from '../theme/tokens.gen'

// 语义色的再导出: 老消费方 (EmployeesRoster / EmployeeActivityBar) 不改 import
export { statusTone } from '../theme/semantic'
export { RISK_TONES as RISK_TONE_BY_RISK } from '../theme/semantic'

/**
 * 从计算样式读一个 CSS 变量。
 * @param name CSS 变量名(带 --)
 * @param fallback 样式表尚未加载时(首帧 / 单元测试)用 —— 取 tokens.gen 值
 */
export function cssToken(name: string, fallback: string): string {
  if (typeof document === 'undefined' || typeof window === 'undefined') return fallback
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

/** canvas 用的图表色阶投影 (单主题: 只有一档, 色阶直接来自 tokens.css)。 */
export interface ChartAccent {
  accent: string
  strong: string
  deep: string
  muted: string
}

/** 图表的"品牌色阶": 同一色相的三档明度, 用于渐变区间 (每次调用现读)。 */
export function getChartAccent(): ChartAccent {
  return {
    accent: cssToken('--brand', tokens.brand),
    strong: cssToken('--brand-text', tokens.brandText),
    deep: cssToken('--brand-active', tokens.brandActive),
    muted: cssToken('--text-tertiary', tokens.textTertiary),
  }
}

/** 图表分类色板 (G2 的 categorical scale, 每次调用现读)。 */
export function getChartPalette(): string[] {
  return [
    cssToken('--chart-1', tokens.chart1),
    cssToken('--chart-2', tokens.chart2),
    cssToken('--chart-3', tokens.chart3),
    cssToken('--chart-4', tokens.chart4),
    cssToken('--chart-5', tokens.chart5),
    cssToken('--chart-6', tokens.chart6),
    cssToken('--chart-7', tokens.chart7),
    cssToken('--chart-8', tokens.chart8),
  ]
}

/**
 * React 组件的 canvas 色板入口: 读一次 computed style, 返回**稳定引用**。
 *
 * ⭐ 单主题 (2026-10-29): 没有第二档 ⇒ 色板不会变 ⇒ memo 依赖恒为 []。
 *   保留 hook 形态 (而不是退回模块级常量) 是因为 G2 拿到**同引用**不会重画 ——
 *   这是 DashboardView 模块级常量时代的既有契约, hook 版继续遵守。
 */
export function useChartTheme(): { mode: string; palette: string[]; accent: ChartAccent } {
  return useMemo(
    () => ({ mode: 'light', palette: getChartPalette(), accent: getChartAccent() }),
    [],
  )
}
