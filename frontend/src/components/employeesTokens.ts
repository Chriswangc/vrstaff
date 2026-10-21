/**
 * employeesTokens.ts — 员工/图谱/大盘视图的 **canvas 场景**token 读取层
 *
 * ⭐ 职责收窄 (antd-x-restyle-spec D2): 语义色映射 (风险档/任务状态/意图)
 *   已全部收口到 theme/semantic.ts —— 这里不再定义第二份。本文件只剩
 *   canvas 专属的两件事:
 *
 *   1. cssToken(): G6(知识图谱)与 AntV Charts(大盘)都走 **canvas**,
 *      `fillStyle` **不解析 CSS var()** —— 这是硬约束, 不是疏忽。
 *      但也不能因此把色值抄成第二份: tokens.css 一改, 图谱和大盘就会静默
 *      停留在旧配色。折中: 运行时**读一次** token, token 仍是唯一真相源。
 *      浅色是唯一主题且不切换, 所以读一次就够, 不需要监听 theme 变化。
 *   2. CHART_ACCENT: 图表的"品牌色阶"投影。
 *
 *   ⚠️ 语义色消费方请直接 import theme/semantic.ts; 本文件的 re-export
 *      只为 EmployeeActivityBar / EmployeesRoster 的既有引用兜底。
 *   ⚠️ cssToken 的 fallback 一律传 tokens.gen 的值 (theme/tokens.gen.ts),
 *      不要再写字面量 hex —— 那会变成第三份色值定义。
 */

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

/**
 * 图表的"品牌色阶": 同一色相的三档明度, 用于渐变区间。
 *
 * ⚠️ 键名按**角色**命名而不是按明暗命名 —— 浅色主题下"浅/深"会骗人
 *   (浅底上更亮的品牌色反而更看不清)。accent=标准档, strong=更重的一档,
 *   deep=最深的一档。
 */
export const CHART_ACCENT = {
  accent: cssToken('--brand', tokens.brand),
  strong: cssToken('--brand-text', tokens.brandText),
  deep: cssToken('--brand-active', tokens.brandActive),
  muted: cssToken('--text-tertiary', tokens.textTertiary),
}

/**
 * 图表分类色板 (G2 的 categorical scale)。
 *
 * ⭐ 浅色化的一个隐性债: 大盘此前用 G2 内置 `theme="dark"` 的调色板,
 *   那是**和产品语义无关**的一套颜色 —— 于是"大盘看起来和全站不是一套"。
 *   现在改成受 token 管的 8 色, 分类色第一次属于这个产品。
 * ⚠️ canvas 消费方, 保持字面量 (cssToken 运行时读一次)。
 */
export const CHART_PALETTE = [
  cssToken('--chart-1', tokens.chart1),
  cssToken('--chart-2', tokens.chart2),
  cssToken('--chart-3', tokens.chart3),
  cssToken('--chart-4', tokens.chart4),
  cssToken('--chart-5', tokens.chart5),
  cssToken('--chart-6', tokens.chart6),
  cssToken('--chart-7', tokens.chart7),
  cssToken('--chart-8', tokens.chart8),
]
