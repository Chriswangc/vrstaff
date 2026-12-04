/**
 * api/dashboard.ts — 首页大盘统计 API
 * 单端点一次性返回 KPI / 趋势 / 热点 / 图谱 / 文档 / FAQ.
 */

import { request } from './client'

/** 大盘聚合响应结构 */
export interface DashboardStats {
  kpi: {
    /**
     * ⭐ **当前用户可见**的文档总数 (2026-10-30 批次 8-L)。
     *
     * 与 GET /api/documents 对同一用户给出**同一个集合** ——
     * 之前大盘走 COUNT(*) FROM documents (无权限过滤),
     * 文档管理页走 permitted 过滤 ⇒ 同一产品两个「文档总数」。
     *
     * ⚠️ 含导入失败/导入中的文档: 它们确实在知识库里(文档页列着它们,
     *   带状态徽标), 抠掉只会让"总数"名不副实, 且让失败在
     *   「按状态」分布里彻底隐身。失败文档对 chunk_count 的贡献天然是 0。
     */
    doc_count: number
    /** 可见文档的真实分片总数 (失败文档贡献 0) */
    chunk_count: number
    node_count: number
    relation_count: number
    conversation_count: number
    question_count: number
  }
  /**
   * ⭐ 口径窗口天数 (2026-10-30 批次 8-L)。
   *
   * ⭐ 为什么前端不许自己写死"30 天":
   *   那是**第二份真相源** —— 后端窗口一改, 界面就在撒谎。
   *   界面所有"N 天"的文案都读这个字段。
   */
  window_days: number
  /**
   * ⭐ 窗口内(近 window_days 天)的提问总数。
   *
   * 与 kpi.question_count **同窗口** ⇒ 同屏两个数可互相验算。
   */
  window_question_count: number
  /**
   * ⭐ 热点聚合实际**采样**了多少条提问 (上限 5000, 防全表扫描)。
   */
  hot_sampled: number
  /**
   * ⭐ 热点采样是否被上限**截断**了。
   *
   * 截断了就必须说清楚 —— 不能让读者以为"近 30 天所有提问"都被统计了。
   */
  hot_truncated: boolean
  trend: { date: string; count: number }[]
  hot_keywords: { keyword: string; count: number }[]
  hot_questions: { question: string; count: number }[]
  graph_labels: { label: string; count: number }[]
  doc_types: { type: string; count: number }[]
  doc_status: { status: string; count: number }[]
  recent_docs: {
    id: string
    name: string
    type: string
    chunk_count: number
    status: string
    created_at: string
  }[]
  faq_categories: { category: string; count: number }[]
  /**
   * ⭐⭐ 降级标志 (2026-10-31 批次 8-T)。
   *
   * Neo4j 不可用时后端返回 0 节点 / 0 关系 —— 而「知识图谱是空的」与
   * 「图谱取不到」在界面上完全一样 ⇒ 一次 Neo4j 故障被读成"图谱是空的"。
   * ⇒ true = 这块**算不出来**, 界面必须显示「取不到」。
   */
  graph_degraded?: boolean
  /** FAQ 分类同理 (ChromaDB 取不到时返回 []) */
  faq_degraded?: boolean
}

/** 拉取首页大盘数据 (全员可访问) */
export async function getDashboardStats(): Promise<DashboardStats> {
  return request<DashboardStats>('/dashboard/stats')
}
