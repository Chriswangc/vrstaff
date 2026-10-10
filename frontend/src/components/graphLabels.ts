/**
 * graphLabels.ts — 知识图谱节点标签的中文名映射
 *
 * ⭐ 独立成模块的原因: DashboardView 只需要这份映射, 却曾从 GraphView
 *   导入它 —— 而 GraphView 顶部静态 import @antv/g6 (~1MB), 这条导入边
 *   会把 G6 整个拖进 dashboard 的依赖图, 让 GraphView 无法被 App.tsx
 *   懒加载。拆开后两边都引这个小模块, G6 只跟随 GraphView 的异步块加载。
 */

export const LABEL_NAMES: Record<string, string> = {
  Product: '内部系统',
  Feature: '功能模块',
  ErrorCode: '错误码',
  Policy: '运维制度',
  Department: '技术团队',
  Restriction: '系统限制',
  FAQ: '常见问题',
  PricePlan: 'SLA 等级',
  Document: '导入文档',
}
