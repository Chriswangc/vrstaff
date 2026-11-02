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
