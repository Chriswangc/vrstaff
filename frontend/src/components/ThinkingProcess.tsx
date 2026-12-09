/**
 * ThinkingProcess 组件 — 思考过程渲染入口
 *
 * 级别: L4 学习路线 — 前端扩展
 * 对应 SPEC: 6.1 ThinkingProcess 多模式可视化
 * 对应面试题: Q4 Agentic RAG vs 传统 RAG 差异(可视化展示)
 *
 * 设计思路:
 *  1. `mode` prop 切换渲染器:
 *     - 'static': **生产链路唯一使用的模式** → 委托给 ToolActivityList
 *       (工具活动行: 一次工具调用一行, 见该文件头)
 *     - 'react' / 'plan_solve' / 'self_reflect' / 'agentic_rag' / 'multi_agent':
 *       教学演示模式, 生产链路不调用
 *  2. 数据契约: SSE `step` 事件 (规约决策 11) —— `{stage, name, detail, ms}`
 *  3. 视觉规范: 配色全部走 tokens.css 的语义 token
 *
 * ⭐ 2026-12-09 视觉重构 (批次 1a):
 *   旧编排 (意图识别 / a2a 派单 / 判定段落门控 / 安全护栏 / 实体抽取) 已随
 *   `app/graph/` 一起删除, 后端**永不下发** `data.intent` / `data.kind` /
 *   `data.probabilities` / `data.judgment_gate` / `data.entities` 这些键
 *   ⇒ 读它们的 StepDetail 分支是**永不渲染的死 UI**, 连同约 200 行 CSS 一起摘掉。
 *   现在 static 模式只渲染后端真的会给的东西: 工具活动。
 *
 * ⚠️ 关于 2-5 号演示模式 (@deprecated, 保留勿删):
 *   它们**生产链路不调用** —— ChatWindow 只传 mode="static"。
 *   保留原因: LEARN.md「前端 ThinkingProcess 5 模式」把它们列为已完成交付项,
 *   CHANGELOG.md / docs/archive/interview/05_agent_product_frontend.md 均引用,
 *   .github/CODEOWNERS 把本文件划给 curriculum-team。删掉会让上述文档当场失真;
 *   若要下线, 先同步这四处文档 + CODEOWNERS。
 *   新增能力请加在 static 模式 (即 ToolActivityList) 里, 不要新增 mode 分支 ——
 *   分支越多, 生产链路与演示代码的漂移越大。
 */

import React from 'react'
import {
  BranchesOutlined,
  BulbOutlined,
  NodeIndexOutlined,
  ApartmentOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
} from '@ant-design/icons'
import { Tooltip, Empty } from 'antd'
import SemanticTag from './SemanticTag'
import ToolActivityList from './ToolActivityList'
import { cssVars } from '../theme/cssVars'

// ============================================================
// 类型定义(与后端 SSE step 事件对齐)
// ============================================================

export type ThinkingMode =
  | 'static'
  | 'react'
  | 'plan_solve'
  | 'self_reflect'
  | 'agentic_rag'
  | 'multi_agent'

export interface ThinkingStep {
  step: string          // 步骤标识(内核节点名: agent / tools / safety)
  label: string         // 显示标签(工具名)
  desc: string          // 详细描述(参数/结果摘要)
  status: 'done' | 'running' | 'failed'
  data?: Record<string, any>  // 步骤结构化数据({stage, name, detail, ms})
}

export interface ThinkingProcessProps {
  steps: ThinkingStep[]
  mode?: ThinkingMode
  isStreaming?: boolean
  /** 动态单行"正在思考"指示 — 只保留最新一条, 跑完由 step 接管 */
  thinkingNow?: { step: string; label: string; desc: string } | null
}

// ============================================================
// 配色 — 全部走 tokens.css, 不留硬编码 hex
// ============================================================
const COLORS = {
  primary: 'var(--brand)',
  success: 'var(--success)',
  warning: 'var(--warning)',
  failed: 'var(--danger)',
  muted: 'var(--text-tertiary)',
  // ⚠️ 浅色主题下"次级面/凹陷面"是 bg-hover 而不是 bg-subtle ——
  //   bg-subtle 现在是白, 拿它当底等于没有底 (见 styles/tokens.css 文件头纪律 2)。
  subtle: 'var(--bg-hover)',
  border: 'var(--border-default)',
} as const

// ============================================================
// 状态图标 (演示模式用)
// ============================================================

function StatusIcon({ status }: { status: ThinkingStep['status'] }) {
  if (status === 'running') return <ClockCircleOutlined className="fe-icon-clock" style={cssVars({ '--fe-color': COLORS.warning })} spin />
  if (status === 'failed') return <CloseCircleOutlined className="fe-icon-close" style={cssVars({ '--fe-color': COLORS.failed })} />
  return <CheckCircleOutlined className="fe-icon-check" style={cssVars({ '--fe-color': COLORS.success })} />
}

// ============================================================
// 模式 2: react(嵌套折叠,思考/工具/观察循环) — 演示
// ============================================================

function ReactLoop({ steps }: ThinkingProcessProps) {
  return (
    <div className="tp-process-container">
      <div className="tp-process-header">
        <BranchesOutlined /> ReAct 智能体循环 ({steps.length} 步)
      </div>
      {steps.map((s, i) => (
        <div key={i} className="chat-thinking-step-item fe-border-left" style={cssVars({ '--fe-border-left': `2px solid ${COLORS.primary}` })}>
          <div className="chat-thinking-step-tag-row">
            {/* 演示模式: 逻辑/结构保持原样, 只有 Tag 色值随全站语义色收口迁移 */}
            <SemanticTag
              tone={
                s.status === 'failed'
                  ? 'var(--danger)'
                  : s.status === 'running'
                    ? 'var(--warning)'
                    : 'var(--brand-text)'
              }
            >
              Iteration {i + 1}
            </SemanticTag>
            <StatusIcon status={s.status} />
            <span className="chat-thinking-actor-name">{s.label}</span>
            {s.data?.tool_name && (
              <Tooltip title="工具调用">
                <SemanticTag tone="var(--accent-violet)">{s.data.tool_name}</SemanticTag>
              </Tooltip>
            )}
          </div>
          <div className="chat-thinking-step-desc-text">
            {s.desc}
          </div>
        </div>
      ))}
    </div>
  )
}

// ============================================================
// 模式 3: plan_solve(左侧 Plan + 右侧执行日志) — 演示
// ============================================================

function PlanSolveView({ steps }: ThinkingProcessProps) {
  const planSteps = steps.filter((s) => s.step === 'plan')
  const executeSteps = steps.filter((s) => s.step === 'execute')
  return (
    <div className="tp-process-container">
      <div className="tp-process-header">
        <BulbOutlined /> Plan-and-Solve(计划 {planSteps.length} 步 / 已执行 {executeSteps.length})
      </div>
      <div className="chat-thinking-plan-exec-row">
        {/* 左侧 Plan */}
        <div className="chat-thinking-plan-column fe-border-right" style={cssVars({ '--fe-border-right': `1px solid ${COLORS.border}` })}>
          <div className="tp-process-subheader">计划</div>
          {planSteps.map((s, i) => (
            <div key={i} className="chat-thinking-plan-step-row">
              <SemanticTag tone="var(--brand-text)">{i + 1}</SemanticTag>
              <span>{s.label}</span>
            </div>
          ))}
        </div>
        {/* 右侧 执行日志 */}
        <div className="chat-thinking-exec-column">
          <div className="tp-process-subheader">▶ 执行日志</div>
          {executeSteps.length === 0 ? (
            <Empty description="等待执行" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            executeSteps.map((s, i) => (
              <div key={i} className="chat-progress-item">
                <StatusIcon status={s.status} />
                <span className="chat-thinking-step-text">{s.desc}</span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

// ============================================================
// 模式 4: self_reflect(版本对比) — 演示
// ============================================================

function SelfReflectView({ steps }: ThinkingProcessProps) {
  const drafts = steps.filter((s) => s.step === 'generate')
  return (
    <div className="tp-process-container">
      <div className="tp-process-header">
        <BulbOutlined /> Self-Reflect(已生成 {drafts.length} 个版本)
      </div>
      {drafts.map((s, i) => (
        <div key={i} className="chat-thinking-draft-item fe-border-left" style={cssVars({ '--fe-border-left': `3px solid ${COLORS.primary}` })}>
          <SemanticTag tone="var(--accent-violet)">v{i + 1}</SemanticTag>
          <span className="chat-thinking-step-text">{s.label}</span>
        </div>
      ))}
    </div>
  )
}

// ============================================================
// 模式 5: agentic_rag(横向步骤条) — 演示
// ============================================================

function AgenticRAGView({ steps }: ThinkingProcessProps) {
  return (
    <div className="tp-process-container">
      <div className="tp-process-header">
        <NodeIndexOutlined /> Agentic RAG 多跳检索 ({steps.length} 步)
      </div>
      <div className="chat-thinking-rag-steps">
        {steps.map((s, i) => (
          <React.Fragment key={i}>
            <SemanticTag
              tone={
                s.status === 'failed'
                  ? 'var(--danger)'
                  : s.status === 'running'
                    ? 'var(--warning)'
                    : 'var(--brand-text)'
              }
              className="fe-tag-pad"
            >
              {i + 1}. {s.label}
            </SemanticTag>
            {i < steps.length - 1 && <span className="fe-color" style={cssVars({ '--fe-color': COLORS.primary })}>→</span>}
          </React.Fragment>
        ))}
      </div>
    </div>
  )
}

// ============================================================
// 模式 6: multi_agent(树形 Supervisor 调度) — 演示
// ============================================================

function MultiAgentView({ steps }: ThinkingProcessProps) {
  return (
    <div className="tp-process-container">
      <div className="tp-process-header">
        <ApartmentOutlined /> Multi-Agent Supervisor 调度 ({steps.length} 步)
      </div>
      <div className="chat-thinking-supervisor-steps">
        {steps.map((s, i) => (
          <div key={i} className="chat-thinking-supervisor-step-row">
            <span className="fe-color" style={cssVars({ '--fe-color': COLORS.primary })}>├─</span>
            <span className="chat-thinking-supervisor-step-label">{s.label}</span>
            {s.data?.sub_agents && (
              <div className="chat-thinking-sub-agent-list">
                {s.data.sub_agents.map((w: string, j: number) => (
                  <SemanticTag key={j} tone="var(--accent-cyan)" className="fe-tag-tiny">{w}</SemanticTag>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

// ============================================================
// 组件入口(根据 mode 选择对应渲染器)
// ============================================================
// ⚠️ 容器刻意**没有**边框和底色 —— 思考详情是链路带展开态的**内容区**,
//   外框由链路带提供; 再套一个盒子就成了"框套框"。

export function ThinkingProcess({ steps, mode = 'static', isStreaming, thinkingNow }: ThinkingProcessProps) {
  if (mode === 'react') return <ReactLoop steps={steps} isStreaming={isStreaming} />
  if (mode === 'plan_solve') return <PlanSolveView steps={steps} isStreaming={isStreaming} />
  if (mode === 'self_reflect') return <SelfReflectView steps={steps} isStreaming={isStreaming} />
  if (mode === 'agentic_rag') return <AgenticRAGView steps={steps} isStreaming={isStreaming} />
  if (mode === 'multi_agent') return <MultiAgentView steps={steps} isStreaming={isStreaming} />
  // ⭐ static (生产链路): 工具活动行 —— 一次工具调用一行, 不再是"思考过程 (N 步)"
  return <ToolActivityList steps={steps} isStreaming={isStreaming} thinkingNow={thinkingNow} />
}

export default ThinkingProcess
