/**
 * ThinkingProcess 组件 — 5 种渲染模式
 *
 * 级别: L4 学习路线 — 前端扩展
 * 对应 SPEC: 6.1 ThinkingProcess 5 模式(静态/ReAct/Plan-and-Solve/Agentic RAG/Multi-Agent)
 * 对应面试题: Q4 Agentic RAG vs 传统 RAG 差异(可视化展示)
 *
 * 设计思路:
 *  1. 5 种模式通过 `mode` prop 切换:
 *     - 'static': 时间线列表(现有 L0 默认)
 *     - 'react': 嵌套折叠(思考/工具/观察循环)
 *     - 'plan_solve': 左侧 Plan + 右侧执行日志
 *     - 'agentic_rag': 横向步骤条(查询改写→检索→评估→生成→反思)
 *     - 'multi_agent': 树形结构(Supervisor → SubAgent → Tool)
 *  2. 数据契约: SSE 事件 step_type 字段标识模式,data 字段携带步骤内容
 *  3. 视觉规范:
 *     - 不同模式用不同 Ant Design 图标前缀
 *     - 配色: 主色 #1677ff, 成功 #52c41a, 评估中 #faad14, 失败 #ff4d4f
 */

import React from 'react'
import {
  CodeSandboxOutlined,
  BranchesOutlined,
  BulbOutlined,
  NodeIndexOutlined,
  ApartmentOutlined,
  ThunderboltOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
} from '@ant-design/icons'
import { Tag, Tooltip, Empty } from 'antd'

// ============================================================
// 类型定义(与后端 SSE step_type 对齐)
// ============================================================

export type ThinkingMode =
  | 'static'
  | 'react'
  | 'plan_solve'
  | 'self_reflect'
  | 'agentic_rag'
  | 'multi_agent'

export interface ThinkingStep {
  step: string          // 步骤标识(如 'intent_recognition' / 'retrieve' / 'supervisor')
  label: string         // 显示标签(如 '意图识别' / '检索 KB')
  desc: string          // 详细描述
  status: 'done' | 'running' | 'failed'
  data?: Record<string, any>  // 步骤结构化数据(如 retrieval_results / tool_calls)
}

export interface ThinkingProcessProps {
  steps: ThinkingStep[]
  mode?: ThinkingMode
  isStreaming?: boolean
}

// ============================================================
// 配色常量
// ============================================================

const COLORS = {
  primary: '#1677ff',
  success: '#52c41a',
  warning: '#faad14',
  failed: '#ff4d4f',
  subtle: 'var(--bg-subtle, #fafafa)',
  border: 'var(--border-default, #d9d9d9)',
}

const MODE_META: Record<ThinkingMode, { icon: React.ReactNode; label: string }> = {
  static: { icon: <CodeSandboxOutlined />, label: '静态链路' },
  react: { icon: <BranchesOutlined />, label: 'ReAct 循环' },
  plan_solve: { icon: <BulbOutlined />, label: 'Plan-and-Solve' },
  self_reflect: { icon: <BulbOutlined />, label: 'Self-Reflect' },
  agentic_rag: { icon: <NodeIndexOutlined />, label: 'Agentic RAG' },
  multi_agent: { icon: <ApartmentOutlined />, label: 'Multi-Agent' },
}

// ============================================================
// 状态图标
// ============================================================

function StatusIcon({ status }: { status: ThinkingStep['status'] }) {
  if (status === 'running') return <ClockCircleOutlined style={{ color: COLORS.warning }} spin />
  if (status === 'failed') return <CloseCircleOutlined style={{ color: COLORS.failed }} />
  return <CheckCircleOutlined style={{ color: COLORS.success }} />
}

// ============================================================
// 模式 1: static(时间线列表,现有 L0 默认)
// ============================================================

function StaticTimeline({ steps, isStreaming }: ThinkingProcessProps) {
  if (steps.length === 0) {
    return isStreaming ? (
      <div style={streamingBoxStyle}>
        <ThunderboltOutlined spin />
        正在分析您的问题…
      </div>
    ) : null
  }
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        思考过程 ({steps.length} 步)
      </div>
      {steps.map((s, i) => (
        <div key={i} style={stepRowStyle}>
          <StatusIcon status={s.status} />
          <span style={{ fontWeight: 600, color: 'var(--text-primary, #262626)' }}>{s.label}</span>
          <span style={{ color: 'var(--text-tertiary, #8c8c8c)', fontSize: 11 }}>{s.desc}</span>
        </div>
      ))}
    </div>
  )
}

// ============================================================
// 模式 2: react(嵌套折叠,思考/工具/观察循环)
// ============================================================

function ReactLoop({ steps }: ThinkingProcessProps) {
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        <BranchesOutlined /> ReAct 智能体循环 ({steps.length} 步)
      </div>
      {steps.map((s, i) => (
        <div key={i} style={{ marginLeft: 12, padding: '6px 10px', borderLeft: `2px solid ${COLORS.primary}` }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Tag color={s.status === 'failed' ? 'red' : s.status === 'running' ? 'gold' : 'blue'}>
              Iteration {i + 1}
            </Tag>
            <StatusIcon status={s.status} />
            <span style={{ fontWeight: 600 }}>{s.label}</span>
            {s.data?.tool_name && (
              <Tooltip title="工具调用">
                <Tag color="purple">{s.data.tool_name}</Tag>
              </Tooltip>
            )}
          </div>
          <div style={{ marginTop: 4, fontSize: 11, color: 'var(--text-tertiary, #8c8c8c)' }}>
            {s.desc}
          </div>
        </div>
      ))}
    </div>
  )
}

// ============================================================
// 模式 3: plan_solve(左侧 Plan + 右侧执行日志)
// ============================================================

function PlanSolveView({ steps }: ThinkingProcessProps) {
  const planSteps = steps.filter((s) => s.step === 'plan')
  const executeSteps = steps.filter((s) => s.step === 'execute')
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        <BulbOutlined /> Plan-and-Solve(计划 {planSteps.length} 步 / 已执行 {executeSteps.length})
      </div>
      <div style={{ display: 'flex', gap: 12, marginTop: 8 }}>
        {/* 左侧 Plan */}
        <div style={{ flex: '0 0 40%', borderRight: `1px solid ${COLORS.border}`, paddingRight: 12 }}>
          <div style={subHeaderStyle}>计划</div>
          {planSteps.map((s, i) => (
            <div key={i} style={{ padding: '4px 0', display: 'flex', gap: 6, alignItems: 'center' }}>
              <Tag color="blue">{i + 1}</Tag>
              <span>{s.label}</span>
            </div>
          ))}
        </div>
        {/* 右侧 执行日志 */}
        <div style={{ flex: 1 }}>
          <div style={subHeaderStyle}>▶ 执行日志</div>
          {executeSteps.length === 0 ? (
            <Empty description="等待执行" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            executeSteps.map((s, i) => (
              <div key={i} style={{ padding: '4px 0', fontSize: 12 }}>
                <StatusIcon status={s.status} />
                <span style={{ marginLeft: 6 }}>{s.desc}</span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

// ============================================================
// 模式 4: self_reflect(版本对比)
// ============================================================

function SelfReflectView({ steps }: ThinkingProcessProps) {
  const drafts = steps.filter((s) => s.step === 'generate')
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        <BulbOutlined /> Self-Reflect(已生成 {drafts.length} 个版本)
      </div>
      {drafts.map((s, i) => (
        <div key={i} style={{ padding: '6px 10px', borderLeft: `3px solid ${COLORS.primary}` }}>
          <Tag color="purple">v{i + 1}</Tag>
          <span style={{ marginLeft: 6 }}>{s.label}</span>
        </div>
      ))}
    </div>
  )
}

// ============================================================
// 模式 5: agentic_rag(横向步骤条)
// ============================================================

function AgenticRAGView({ steps }: ThinkingProcessProps) {
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        <NodeIndexOutlined /> Agentic RAG 多跳检索 ({steps.length} 步)
      </div>
      <div style={{ display: 'flex', gap: 4, alignItems: 'center', flexWrap: 'wrap', marginTop: 8 }}>
        {steps.map((s, i) => (
          <React.Fragment key={i}>
            <Tag
              color={s.status === 'failed' ? 'red' : s.status === 'running' ? 'gold' : 'blue'}
              style={{ padding: '4px 8px', fontSize: 11 }}
            >
              {i + 1}. {s.label}
            </Tag>
            {i < steps.length - 1 && <span style={{ color: COLORS.primary }}>→</span>}
          </React.Fragment>
        ))}
      </div>
    </div>
  )
}

// ============================================================
// 模式 6: multi_agent(树形 Supervisor 调度)
// ============================================================

function MultiAgentView({ steps }: ThinkingProcessProps) {
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        <ApartmentOutlined /> Multi-Agent Supervisor 调度 ({steps.length} 步)
      </div>
      <div style={{ marginTop: 8 }}>
        {steps.map((s, i) => (
          <div key={i} style={{ padding: '4px 0', marginLeft: 12 }}>
            <span style={{ color: COLORS.primary }}>├─</span>
            <span style={{ marginLeft: 6, fontWeight: 600 }}>{s.label}</span>
            {s.data?.sub_agents && (
              <div style={{ marginLeft: 24, marginTop: 4 }}>
                {s.data.sub_agents.map((w: string, j: number) => (
                  <Tag key={j} color="cyan" style={{ marginRight: 4 }}>{w}</Tag>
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
// 通用样式
// ============================================================

const containerStyle: React.CSSProperties = {
  padding: '10px 12px',
  background: COLORS.subtle,
  border: `1px dashed ${COLORS.border}`,
  borderRadius: 6,
  marginBottom: 10,
  fontSize: 12,
}

const headerStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--text-tertiary, #8c8c8c)',
  letterSpacing: 0.4,
  textTransform: 'uppercase',
  marginBottom: 6,
  display: 'flex',
  alignItems: 'center',
  gap: 6,
}

const subHeaderStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--text-secondary, #595959)',
  marginBottom: 6,
}

const stepRowStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'flex-start',
  gap: 6,
  color: 'var(--text-secondary, #595959)',
  lineHeight: 1.5,
  padding: '2px 0',
}

const streamingBoxStyle: React.CSSProperties = {
  padding: '8px 12px',
  background: COLORS.subtle,
  border: `1px dashed ${COLORS.border}`,
  borderRadius: 6,
  color: 'var(--text-tertiary, #8c8c8c)',
  fontSize: 12,
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  marginBottom: 10,
}

// ============================================================
// 组件入口(根据 mode 选择对应渲染器)
// ============================================================

export function ThinkingProcess({ steps, mode = 'static', isStreaming }: ThinkingProcessProps) {
  if (mode === 'react') return <ReactLoop steps={steps} isStreaming={isStreaming} />
  if (mode === 'plan_solve') return <PlanSolveView steps={steps} isStreaming={isStreaming} />
  if (mode === 'self_reflect') return <SelfReflectView steps={steps} isStreaming={isStreaming} />
  if (mode === 'agentic_rag') return <AgenticRAGView steps={steps} isStreaming={isStreaming} />
  if (mode === 'multi_agent') return <MultiAgentView steps={steps} isStreaming={isStreaming} />
  return <StaticTimeline steps={steps} isStreaming={isStreaming} />
}

export default ThinkingProcess