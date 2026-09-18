/**
 * api/dashboard.ts — 首页大盘统计 API
 * 单端点一次性返回 KPI / 趋势 / 热点 / 图谱 / 文档 / FAQ.
 */

import { request } from './client'

/** 大盘聚合响应结构 */
export interface DashboardStats {
  kpi: {
    doc_count: number
    chunk_count: number
    node_count: number
    relation_count: number
    conversation_count: number
    question_count: number
  }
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
}

/** 拉取首页大盘数据 (全员可访问) */
export async function getDashboardStats(): Promise<DashboardStats> {
  return request<DashboardStats>('/dashboard/stats')
}
