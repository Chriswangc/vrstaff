/**
 * theme/semantic.ts — 语义色统一模块 (SPEC: antd-x-restyle-spec.md D2)
 *
 * ⭐ 这是**唯一允许出现语义色映射的地方**。此前同一语义各有一套编码:
 *   意图色   ThinkingProcess 的 INTENT_COLOR (antd 预设) vs TraceRail 的
 *            INTENT_TINT (硬编码 rgba, 混进了被禁的 Tailwind blue-500 透明形式)
 *   任务状态 WorkforceView 的 antd 预设 'green'/'red'/'gold'/'blue' vs
 *            employeesTokens 的 statusTone (CSS var)
 *   风险档   stores/workforce 的 RISK_LABELS.color (antd 预设) vs
 *            employeesTokens 的 RISK_TONE_BY_RISK (CSS var)
 * 同一意图在两个面板颜色语言不同、antd Tag 收 var() 被当"自定义色"渲染成
 * 深底白字 —— 都是这张多套真相源的直接后果。现在全部收口到本文件。
 *
 * 硬规则:
 *   1. 全部值经 var(--*) 引用 tokens.css —— 本文件**禁止裸 hex / 裸 rgb 三元组**
 *      (rgba(59,130,246,0.10) 那类被禁值的透明形式, 用 color-mix 表达)
 *   2. 弱色底一律 `color-mix(in srgb, var(--x) N%, transparent)`, 不再写 rgba
 *   3. 新增语义先在 tokens.css 落 token, 再来这里映射; 组件里就地挑色的
 *      写法一律走 SemanticTag / 本文件的表
 */

import type { TaskStatus } from '../api/tasks'

// ============================================================
// 意图 → { color: 文字/图标色, tint: 弱色底 }
// ============================================================
// 与后端 ROLE_MAP 的 6 意图对齐。色相语义 (2026-10-26 品牌重塑):
//   knowledge 浅青 = 知识检索辅助色 #379392 的**文字档** (brief 辅助色 1;
//                   #379392 本体 ≈2.9:1 不能作小字, 走 --accent-cyan)
//   business  淡靛紫 = Agent/判定专属 #635B99 (brief 辅助色 2)
//   troubleshoot 琥珀 = 注意/排查中 (与 warning 同相, 但语境是"排障")
//   claim     绿 = 工单闭环 (办理完成导向)
//   transfer  红 = 升级/人工介入 (与 danger 同相)
//   general   中性灰 = 闲聊不参与编码
export type IntentKey =
  | 'knowledge'
  | 'business'
  | 'troubleshoot'
  | 'claim'
  | 'transfer'
  | 'general'

export interface IntentTone {
  /** 文字/图标色 (已过 AA 的 token, 暗底可读) */
  color: string
  /** 弱色底: 徽标/竖条的 10-14% 透明形式 */
  tint: string
}

/** 给定色 var 名生成弱色底 —— 统一透明度口径, 消灭散落的 rgba 手写 */
function tintOf(colorVar: string, pct = 12): string {
  return `color-mix(in srgb, ${colorVar} ${pct}%, transparent)`
}

export const INTENT_TONES: Record<IntentKey, IntentTone> = {
  knowledge: { color: 'var(--accent-cyan)', tint: 'var(--brand-secondary-soft)' },
  business: { color: 'var(--agent-accent)', tint: 'var(--agent-accent-soft)' },
  troubleshoot: { color: 'var(--warning)', tint: tintOf('var(--warning)', 14) },
  claim: { color: 'var(--success)', tint: tintOf('var(--success)') },
  transfer: { color: 'var(--danger)', tint: tintOf('var(--danger)', 14) },
  // ⚠️ general 的弱色底用 bg-hover (凹陷面): bg-subtle 太淡,
  //   拿来做"底"看不出是底 (中性也要看得见它是个底)。
  general: { color: 'var(--text-tertiary)', tint: 'var(--bg-hover)' },
}

/** 后端可能下发本表之外的意图 id —— 兜底必须中性, 不能猜一个彩色 */
export function intentTone(intent: string | undefined | null): IntentTone {
  return (intent && INTENT_TONES[intent as IntentKey]) || INTENT_TONES.general
}

// ============================================================
// 任务状态 → token
// ============================================================
// 语义分组(为什么这么分, 而不是"每个状态一个颜色"):
//   成功   DONE            → 绿
//   失败   FAILED          → 红
//   封路   CANCELLED       → 中性灰(不是失败: "这条路被封了" ≠ "努力过没成")
//   等待人 WAITING_APPROVAL→ 琥珀(需要人介入, 唯一会**卡住**的状态)
//   进行中 EXECUTING/PLANNING/VERIFYING → 品牌色
//   其余(待规划/已规划)    → 中性灰
export const STATUS_TONES: Record<TaskStatus, string> = {
  DONE: 'var(--success)',
  FAILED: 'var(--danger)',
  CANCELLED: 'var(--text-tertiary)',
  WAITING_APPROVAL: 'var(--warning)',
  EXECUTING: 'var(--brand-text)',
  PLANNING: 'var(--brand-text)',
  VERIFYING: 'var(--brand-text)',
  PENDING: 'var(--text-tertiary)',
  PLANNED: 'var(--text-tertiary)',
}

/** 未知状态兜底中性 (后端加了新状态而前端未跟进时, 不猜彩色) */
export function statusTone(status: TaskStatus | string): string {
  return STATUS_TONES[status as TaskStatus] ?? 'var(--text-tertiary)'
}

// ============================================================
// 降级标记 → token (2026-12-04 P1 批次)
// ============================================================
/**
 * ⭐ 为什么单独一个 token 而不是复用 `statusTone`:
 *   降级**不是状态**(任务的 status 仍是 DONE), 是**结果属性** ——
 *   同一份数据上并存两个维度。把它塞进状态色表里会让"状态"那一列
 *   同时说两件事(同一份数据两个口径, 违反批次 8-N 的纪律)。
 *
 * ⭐ 为什么是琥珀(--warning):
 *   琥珀在本项目里表示"需要人介入/留意, 但**不等于失败**"
 *   (与 WAITING_APPROVAL 同族)。降级正是这个语义:
 *   完成了, 但结果不完整 ⇒ 要看, 但不是失败(失败是 --danger)。
 */
export const DEGRADED_TONE = 'var(--warning)'

// ============================================================
// 风险档 → token (TDesign 默认调色板 · DocCRM 对齐)
// ============================================================
// ⭐ --risk-safe/review/warn 是**图形档** (TDesign -5: #2BA471/#E37318/#D54941;
//   状态点/描边/徽标底); 它们在白底只有 3.1~4.3:1, 作小字文字会欠清,
//   所以 SemanticTag 这类文字用途一律走 --risk-*-text (AA 档, TDesign -7)。
//   档位映射: READ=安全绿 · WRITE=品牌蓝(可逆写+审计, 自动执行但留痕)
//   EXTERNAL=待审批琥珀(外部副作用) · DESTRUCTIVE=警告红橙(不可逆)。
//   未知风险与禁用/拒始终态走 --risk-off (中性, "不确定"不该看起来很确定)。
export const RISK_TONES: Record<string, string> = {
  READ: 'var(--risk-safe-text)',
  WRITE: 'var(--brand-text)',
  EXTERNAL: 'var(--risk-review-text)',
  DESTRUCTIVE: 'var(--risk-warn-text)',
}

/** 图形档 (状态点/描边): 与 RISK_TONES 同键, 但取 canvas/图形可用的亮色 */
export const RISK_GRAPHIC_TONES: Record<string, string> = {
  READ: 'var(--risk-safe)',
  WRITE: 'var(--brand)',
  EXTERNAL: 'var(--risk-review)',
  DESTRUCTIVE: 'var(--risk-warn)',
}

export function riskTone(risk: string | undefined | null): string {
  return (risk && RISK_TONES[risk]) || 'var(--risk-off)'
}

// ============================================================
// 动作结局 → token (动作账本的 status 列; 与任务状态是两个域)
// ============================================================
export const ACTION_TONES: Record<string, string> = {
  EXECUTED: 'var(--success)',
  FAILED: 'var(--danger)',
  PENDING_APPROVAL: 'var(--warning)',
  REJECTED: 'var(--text-tertiary)',
  DENIED: 'var(--text-tertiary)',
}

export function actionTone(status: string | undefined | null): string {
  return (status && ACTION_TONES[status]) || 'var(--text-tertiary)'
}

// ============================================================
// 检索来源 → token (SourcesPanel 的来源标签)
// ============================================================
export const SOURCE_TONES: Record<string, string> = {
  vector: 'var(--accent-cyan)',
  doc: 'var(--accent-cyan)',
  bm25: 'var(--warning)',
  graph: 'var(--success)',
  weknora: 'var(--agent-accent)',
  mcp: 'var(--agent-accent)',
}

/**
 * 相关度分档 → token。>=0.6 高(绿) / >0 中(琥珀) / 无分中性。
 * 替换 SourcesPanel 里 `<Tag color={score >= 0.6 ? 'green' : ...}>` 的 antd 预设。
 */
export function relevanceTone(score: number): string {
  if (score >= 0.6) return 'var(--success)'
  if (score > 0) return 'var(--warning)'
  return 'var(--text-tertiary)'
}

// ============================================================
// 文档导入状态 → token (DashboardView 文档概览 / DocumentManager 列表)
// 与后端 documents.status 取值对齐: processing / ok / partial / error
// ============================================================
export const DOC_STATUS_TONES: Record<string, string> = {
  ok: 'var(--success)',
  processing: 'var(--brand-text)',
  partial: 'var(--warning)',
  error: 'var(--danger)',
}

export function docStatusTone(status: string | undefined | null): string {
  return (status && DOC_STATUS_TONES[status]) || 'var(--text-tertiary)'
}

// ============================================================
// 工作态 → token (虚拟办公室)
// ============================================================
// ⭐ 这**不是**任务状态 (STATUS_TONES 那张表), 是"员工此刻在干什么"。
//   两者的差别是本项目最容易被搞混的一处:
//   · STATUS_TONES 说的是**任务**到哪一步了 (9 态)
//   · WORK_STATE_TONES 说的是**人**在忙还是在卡着 (4 态 + unknown)
//   同一个任务 PENDING, 在任务表里是"待规划", 在办公室是"排队待跑"。
//   两张表都留着, 因为它们回答的是两个不同的问题。
//
// ⚠️ unknown 不是一个可选的兜底 —— 它是**必须存在**的第三种读法:
//   "算出来是空闲"与"算不出来"在界面上必须可区分, 否则一次数据库
//   故障会被显示成"六个人都没在干活"(见 app/api/tasks.py 的 _office_stats)。
export type WorkState =
  | 'running'             // 执行中
  | 'awaiting_approval'   // 等审批 (卡着等人批, 不是"在忙")
  | 'queued'              // 排队待跑
  | 'idle'                // 空闲
  | 'unknown'             // 状态未知 (判据不可信)

export const WORK_STATE_TONES: Record<WorkState, string> = {
  running: 'var(--brand-text)',
  awaiting_approval: 'var(--warning)',
  queued: 'var(--text-tertiary)',
  idle: 'var(--text-tertiary)',
  unknown: 'var(--text-tertiary)',
}

/** 未知/缺失的工作态 → 中性。绝不猜一个彩色出来。 */
export function workStateTone(state: WorkState | string | undefined | null): string {
  return (state && WORK_STATE_TONES[state as WorkState]) || 'var(--text-tertiary)'
}
