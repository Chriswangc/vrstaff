/**
 * DemoBadge — 「演示档」角标
 *
 * ⭐ 为什么必须有它 (2026-10-26 品牌重塑引入):
 *   新的总览全局控制面板 / 检索权重 / 评测集 / 守卫报表里, 有一部分
 *   数据是**前端演示态**(后端能力尚不存在, 见 brand-restyle-spec §接线深度)。
 *   演示数据如果不标, 会被当成真实数据 —— "演示被当真"比"没有这个面板"更糟
 *   (用户会拿演示数字做决策)。
 *   规则: **凡是演示数据, 所在面板必须挂本角标** (data-testid="demo-badge")。
 *
 * 视觉: 中性灰弱底 + 虚线描边 (虚线 = "未接线"的视觉语言), 不用彩色 ——
 * 它不是状态, 是数据来源声明。
 */
export default function DemoBadge({ title = '演示档：该数据为前端演示状态，未接后端' }: { title?: string }) {
  return (
    <span
      className="demo-badge"
      data-testid="demo-badge"
      title={title}
    >
      演示档
    </span>
  )
}

/**
 * ⭐⭐ 演示档标记的**识别与剥离** (2026-11-19 批次 UX-v3 · 设计 P0-11)。
 *
 * 背景: 后端把演示标记混在**能力名**里下发 (实测: "财务系统 (demo)")。
 * ⇒ 「(demo)」只是普通文本, 用户读到的是"这个能力叫财务系统 (demo)",
 *   而不是"这是演示数据" —— 而演示数据必须挂 DemoBadge (R-8)。
 *
 * ⚠️ 这是**兜底**: 后端该补一个独立的 `is_demo: boolean` 字段
 *   (后端负责人跟进项)。字段到位前, 前端先剥后缀再挂角标。
 *
 * ⭐ 为什么住在 DemoBadge.tsx: 「怎么认出演示数据」与「演示数据长什么样」
 *   是同一件事的两面 ⇒ 规则只写一处 (名册页与员工工作台都消费它)。
 */
export const DEMO_SUFFIX = /\s*\(demo\)\s*$/i

export function splitDemoSuffix(name: string): { label: string; isDemo: boolean } {
  const isDemo = DEMO_SUFFIX.test(name)
  return { label: isDemo ? name.replace(DEMO_SUFFIX, '').trim() : name, isDemo }
}
