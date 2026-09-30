/**
 * ThinkingProcess 组件 — 5 种渲染模式
 *
 * 级别: L4 学习路线 — 前端扩展
 * 对应 SPEC: 6.1 ThinkingProcess 5 模式(静态/ReAct/Plan-and-Solve/Agentic RAG/Multi-Agent)
 * 对应面试题: Q4 Agentic RAG vs 传统 RAG 差异(可视化展示)
 *
 * 设计思路:
 *  1. 5 种模式通过 `mode` prop 切换:
 *     - 'static': 时间线列表(现有 L0 默认) ← **生产链路唯一使用的模式**
 *     - 'react': 嵌套折叠(思考/工具/观察循环)
 *     - 'plan_solve': 左侧 Plan + 右侧执行日志
 *     - 'agentic_rag': 横向步骤条(查询改写→检索→评估→生成→反思)
 *     - 'multi_agent': 树形结构(Supervisor → SubAgent → Tool)
 *  2. 数据契约: SSE 事件 step_type 字段标识模式,data 字段携带步骤内容
 *  3. 视觉规范: 配色全部走 tokens.css 的语义 token (--brand/--success/
 *     --warning/--danger), 与全站唯一色源一致
 *
 * ⚠️ 关于 2-5 号模式 (@deprecated, 保留勿删):
 *   它们**生产链路不调用** —— ChatWindow 只传 mode="static"。
 *   保留原因: LEARN.md「前端 ThinkingProcess 5 模式」把 5 模式列为已完成
 *   交付项并勾了 [x], CHANGELOG.md / docs/interview/05_agent_product_frontend.md
 *   均引用"六模式可视化", .github/CODEOWNERS 把本文件划给 curriculum-team。
 *   删掉会让上述文档当场失真。若要下线, 先同步这四处文档 + CODEOWNERS。
 *   新增能力请加在 static 模式 (即 StepDetail) 里, 不要新增 mode 分支 ——
 *   分支越多, 生产链路与演示代码的漂移越大。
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
  /** 动态单行"正在思考"指示 — 只保留最新一条, 跑完由 step 接管 */
  thinkingNow?: { step: string; label: string; desc: string } | null
}

// ============================================================
// 配色 — 全部走 tokens.css, 不留硬编码 hex
// ============================================================
// ⚠️ 原来这里是 AntD 旧色 (#1677ff / #52c41a / #faad14 / #ff4d4f / #bfbfbf),
//   与全站 token 体系的 --brand / --success / --warning / --danger 全部冲突 ——
//   表现为**同一个界面里蓝色出现两种值**(链路带是 #3B82F6, 这里还是 #1677ff)。
//   G2 图表那样的 canvas 渲染确实不能读 CSS var, 但普通 DOM 可以;
//   拿"可能渲不到 var()" 当理由留在组件里, 等于把不一致写进了代码。
const COLORS = {
  primary: 'var(--brand)',
  success: 'var(--success)',
  warning: 'var(--warning)',
  failed: 'var(--danger)',
  muted: 'var(--text-tertiary)',
  subtle: 'var(--bg-subtle)',
  border: 'var(--border-default)',
} as const

/** 段落门控路由标签 */
const GATE_LABELS: Record<string, string> = {
  include: '进证据块',
  conflicting_evidence: '进冲突块',
  drop: '丢弃',
  unscored: '未打分',
  unavailable: '判定模型不可用',
  pass: '放行',
  review: '转人工复核',
  block: '拦截',
}

const GATE_COLORS: Record<string, string> = {
  include: 'green',
  conflicting_evidence: 'gold',
  drop: 'default',
  unscored: 'default',
  unavailable: 'default',
}

/**
 * ⚠️ 意图徽标的**兜底**文案, 不是真相源。
 *
 * 真值由后端 SSE 的 `intent_label` / `intent_badge` 下发（见 chat.py
 * `_build_step_payload` 的 intent_recognition 分支, 数据来自
 * DomainProfile）。此前本文件与 TraceRail.tsx 各有一份 INTENT_LABEL,
 * 而两者对 troubleshoot 给出不同中文（"排障" / "故障排查"）——
 * 同一屏上两个面板对同一个意图显示不同名字, 用户以为系统前后不一致。
 *
 * 保留这张表只为**后端未下发时不至于显示原始英文 id**; 一旦后端下发,
 * 以后端为准。新增领域时无需改这里。
 */
const INTENT_LABEL_FALLBACK: Record<string, string> = {
  knowledge: '知识',
  business: '业务',
  troubleshoot: '排障',
  claim: '工单',
  transfer: '转人工',
  general: '闲聊',
}

const INTENT_COLOR: Record<string, string> = {
  knowledge: 'blue',
  business: 'purple',
  troubleshoot: 'orange',
  claim: 'green',
  transfer: 'red',
  general: 'default',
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
// 模式 1: static(时间线列表 + 每步可展开详情)
// ============================================================

/** 概率条 — 展示判定模型给的分布, 0~1 映射到宽度 */
function ProbBar({ label, value, highlight }: { label: string; value: number; highlight?: boolean }) {
  return (
    <div style={probRowStyle}>
      <span style={{ ...probLabelStyle, fontWeight: highlight ? 600 : 400 }}>{label}</span>
      <div style={probTrackStyle}>
        <div
          style={{
            ...probFillStyle,
            width: `${Math.max(0, Math.min(1, value)) * 100}%`,
            background: highlight ? COLORS.primary : COLORS.muted,
          }}
        />
      </div>
      <span style={probValueStyle}>{value.toFixed(2)}</span>
    </div>
  )
}

/** 键值明细行 */
function DetailRow({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div style={detailRowStyle}>
      <span style={detailKeyStyle}>{k}</span>
      <span style={detailValStyle}>{v}</span>
    </div>
  )
}

/** 判定来源徽标 — 判定模型接管 vs 回落 DeepSeek */
function SourceTag({ source }: { source: string }) {
  const isDecision = source === 'decision'
  return (
    <Tooltip title={isDecision ? '判定模型 (System One) 高置信接管' : '回落到 DeepSeek 结构化分类'}>
      <Tag color={isDecision ? 'purple' : 'default'} style={{ marginLeft: 6, fontSize: 11 }}>
        {isDecision ? 'Jev 判定' : 'DeepSeek'}
      </Tag>
    </Tooltip>
  )
}

/**
 * 每一步的专属详情。
 * ⭐ 这块是本次改造的重点: 原来只显示 label + desc(一个标签一行),
 *   现在把该环节的**决策依据**摊开 —— 意图的置信度与完整分布、
 *   a2a 的派单去向、检索门控的路由计数、安全层的护栏判定。
 */
function StepDetail({ step }: { step: ThinkingStep }) {
  const d = step.data || {}

  // ---- 意图识别: 来源 + 置信度 + 6 类完整分布 ----
  if (step.step === 'intent_recognition') {
    const probs: Record<string, number> = d.probabilities || {}
    const entries = Object.entries(probs).sort((a, b) => b[1] - a[1])
    return (
      <div style={detailBoxStyle}>
        <DetailRow
          k="判定来源"
          v={<SourceTag source={d.source || 'deepseek'} />}
        />
        {(d.confidence ?? 0) > 0 && (
          <DetailRow k="置信度" v={Number(d.confidence).toFixed(3)} />
        )}
        {entries.length > 0 && (
          <div style={{ marginTop: 4 }}>
            <div style={detailKeyStyle}>完整概率分布</div>
            {entries.map(([k, v]) => (
              <ProbBar key={k} label={k} value={v} highlight={k === d.intent} />
            ))}
            <div style={probHintStyle}>
              分布越接近, 说明这句问话本身越有歧义(如 knowledge/business 边界), 而非模型没把握
            </div>
          </div>
        )}
      </div>
    )
  }

  // ---- a2a: 调度去向 + 判定式工具建议 ----
  if (step.step === 'supervisor' && d.kind === 'a2a') {
    const ts = d.tool_suggestion || {}
    return (
      <div style={detailBoxStyle}>
        <div style={a2aRowStyle}>
          <Tag color="blue">{d.from_agent}</Tag>
          <span style={{ color: COLORS.primary }}>───▶</span>
          <Tag color="geekblue">{d.to_agent}</Tag>
        </div>
        {ts.tool && (
          <>
            <DetailRow k="判定建议工具" v={<Tag color="purple">{ts.tool}</Tag>} />
            {ts.arguments && Object.keys(ts.arguments).length > 0 && (
              <DetailRow
                k="建议参数"
                v={Object.entries(ts.arguments).map(([k, v]) => `${k}=${v}`).join(', ')}
              />
            )}
            <DetailRow
              k="建议置信"
              v={
                <>
                  {Number(ts.confidence ?? 0).toFixed(2)}
                  <Tag color={ts.trusted ? 'green' : 'orange'} style={{ marginLeft: 6, fontSize: 11 }}>
                    {ts.trusted ? '可采信(仅建议)' : '低于门限'}
                  </Tag>
                </>
              }
            />
          </>
        )}
      </div>
    )
  }

  // ---- 检索: 门控路由统计 ----
  if (d.judgment_gate) {
    const g = d.judgment_gate
    return (
      <div style={detailBoxStyle}>
        <DetailRow k="命中段落" v={d.result_count ?? '—'} />
        <div style={{ marginTop: 4 }}>
          <div style={detailKeyStyle}>判定段落门控</div>
          {Object.entries(g).map(([k, v]) => (
            <DetailRow key={k} k={GATE_LABELS[k] || k} v={<Tag color={GATE_COLORS[k] || 'default'}>{String(v)}</Tag>} />
          ))}
        </div>
      </div>
    )
  }

  // ---- 安全层: 4 条规则 + 判定护栏 ----
  if (step.step === 'safety_compliance') {
    const gr = d.guardrail
    return (
      <div style={detailBoxStyle}>
        <DetailRow
          k="合规规则"
          v={
            <span>
              {d.disclaimer ? <Tag color="blue" style={{ marginRight: 4 }}>信息声明</Tag> : null}
              {d.masked ? <Tag color="orange" style={{ marginRight: 4 }}>敏感脱敏</Tag> : null}
              {d.transfer ? <Tag color="red" style={{ marginRight: 4 }}>建议转人工</Tag> : null}
              {!d.disclaimer && !d.masked && !d.transfer ? '无命中' : null}
            </span>
          }
        />
        {gr && (
          <DetailRow
            k="判定护栏"
            v={
              <>
                <Tag color={gr.action === 'block' ? 'red' : gr.action === 'review' ? 'gold' : 'green'}>
                  {GATE_LABELS[gr.action] || gr.action}
                </Tag>
                <span style={{ marginLeft: 6, color: 'var(--text-tertiary)', fontSize: 11 }}>
                  危害度 {Number(gr.severity ?? 0).toFixed(1)}{gr.available ? ' · 仅记录不阻断' : ' · 判定模型不可用'}
                </span>
              </>
            }
          />
        )}
      </div>
    )
  }

  // ---- 实体 ----
  if (step.step === 'entity_extraction' && (d.entities || []).length > 0) {
    return (
      <div style={detailBoxStyle}>
        <DetailRow
          k="抽取实体"
          v={d.entities.map((e: string) => (
            <Tag key={e} color="cyan" style={{ marginRight: 4 }}>{e}</Tag>
          ))}
        />
      </div>
    )
  }

  return null
}

function StaticTimeline({ steps, isStreaming, thinkingNow }: ThinkingProcessProps) {
  if (steps.length === 0) {
    return isStreaming ? (
      <div style={streamingBoxStyle}>
        <ThunderboltOutlined spin />
        {thinkingNow ? (
          <span>
            正在 <b>{thinkingNow.label}</b>
            {thinkingNow.desc ? ` — ${thinkingNow.desc}` : ''}
          </span>
        ) : (
          <span>正在分析您的问题…</span>
        )}
      </div>
    ) : null
  }
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        思考过程 ({steps.length} 步)
        {isStreaming && thinkingNow && (
          <Tag color="processing" style={{ marginLeft: 'auto', fontSize: 11 }}>
            正在 {thinkingNow.label}
          </Tag>
        )}
      </div>
      {steps.map((s, i) => {
        const detail = StepDetail({ step: s }) as React.ReactNode
        return (
          <div key={i} style={stepBlockStyle}>
            <div style={stepRowStyle}>
              <span style={stepIndexStyle}>{i + 1}.</span>
              <StatusIcon status={s.status} />
              <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{s.label}</span>
              {s.desc && <span style={stepDescStyle}>· {s.desc}</span>}
              {/* 意图徽标 — 合并前内联在 ChatWindow 里, 单一真相源后挪到这里。
                  文案优先用后端下发的 intent_label, 兜底才查本地表。 */}
              {s.data?.intent && (
                <Tag color={INTENT_COLOR[s.data.intent] || 'blue'} style={miniTagStyle}>
                  {s.data.intent_label || INTENT_LABEL_FALLBACK[s.data.intent] || s.data.intent}
                </Tag>
              )}
              {/* 检索条数 */}
              {s.data?.result_count !== undefined && (
                <Tag color={s.data.result_count > 0 ? 'green' : 'default'} style={miniTagStyle}>
                  {s.data.result_count} 条
                </Tag>
              )}
            </div>
            {detail}
          </div>
        )
      })}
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
          <div style={{ marginTop: 4, fontSize: 11, color: 'var(--text-tertiary)' }}>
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
// ⚠️ 容器刻意**没有**边框和底色了。
//   原来是一个 `1px dashed` + 灰底的独立盒子, 视觉上等于"这块信息是外挂的、
//   可折叠的、不重要"。现在思考详情是 TraceRail 展开态的**内容区**,
//   外框由链路带提供 —— 虚线盒与链路带首尾相接, 变成两个套在一起的框。
const containerStyle: React.CSSProperties = {
  padding: '2px 0',
  marginBottom: 10,
  fontSize: 12,
}

const headerStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--text-tertiary)',
  letterSpacing: 0.4,
  marginBottom: 6,
  display: 'flex',
  alignItems: 'center',
  gap: 6,
  // ⚠️ 原来这里有 textTransform: 'uppercase' —— 中文没有大写形式,
  //   这条 CSS 对本组件唯一的实际使用者(中文标签)是纯噪音。
}

const subHeaderStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--text-secondary)',
  marginBottom: 6,
}

const stepRowStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'flex-start',
  gap: 6,
  color: 'var(--text-secondary)',
  lineHeight: 1.5,
  padding: '2px 0',
}

const stepBlockStyle: React.CSSProperties = {
  marginBottom: 6,
}

const stepIndexStyle: React.CSSProperties = {
  color: 'var(--brand)',
  fontWeight: 600,
  flexShrink: 0,
}

const miniTagStyle: React.CSSProperties = {
  margin: '0 0 0 4px',
  fontSize: 10,
  lineHeight: '14px',
  padding: '0 4px',
}

const stepDescStyle: React.CSSProperties = {
  color: 'var(--text-tertiary)',
  fontSize: 11,
  marginLeft: 2,
}

const detailBoxStyle: React.CSSProperties = {
  marginTop: 4,
  marginLeft: 22,
  padding: '6px 8px',
  borderLeft: `2px solid ${COLORS.primary}`,
  background: 'var(--bg-subtle)',
  borderRadius: 4,
  fontSize: 11,
  color: 'var(--text-secondary)',
}

const detailRowStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'baseline',
  gap: 8,
  padding: '1px 0',
  flexWrap: 'wrap',
}

const detailKeyStyle: React.CSSProperties = {
  color: 'var(--text-tertiary)',
  minWidth: 72,
  flexShrink: 0,
}

const detailValStyle: React.CSSProperties = {
  flex: 1,
  color: 'var(--text-primary)',
}

const probRowStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  padding: '1px 0',
}

const probLabelStyle: React.CSSProperties = {
  minWidth: 76,
  color: 'var(--text-secondary)',
}

const probTrackStyle: React.CSSProperties = {
  flex: 1,
  height: 5,
  background: 'var(--border-default)',
  borderRadius: 3,
  overflow: 'hidden',
}

const probFillStyle: React.CSSProperties = {
  height: '100%',
  borderRadius: 3,
  transition: 'width .2s ease',
}

const probValueStyle: React.CSSProperties = {
  minWidth: 30,
  textAlign: 'right',
  fontVariantNumeric: 'tabular-nums',
}

const probHintStyle: React.CSSProperties = {
  color: 'var(--text-tertiary)',
  fontSize: 10,
  marginTop: 2,
  lineHeight: 1.4,
}

const a2aRowStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 6,
  marginBottom: 4,
}

const streamingBoxStyle: React.CSSProperties = {
  padding: '8px 12px',
  background: COLORS.subtle,
  border: `1px dashed ${COLORS.border}`,
  borderRadius: 6,
  color: 'var(--text-tertiary)',
  fontSize: 12,
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  marginBottom: 10,
}

// ============================================================
// 组件入口(根据 mode 选择对应渲染器)
// ============================================================

export function ThinkingProcess({ steps, mode = 'static', isStreaming, thinkingNow }: ThinkingProcessProps) {
  if (mode === 'react') return <ReactLoop steps={steps} isStreaming={isStreaming} />
  if (mode === 'plan_solve') return <PlanSolveView steps={steps} isStreaming={isStreaming} />
  if (mode === 'self_reflect') return <SelfReflectView steps={steps} isStreaming={isStreaming} />
  if (mode === 'agentic_rag') return <AgenticRAGView steps={steps} isStreaming={isStreaming} />
  if (mode === 'multi_agent') return <MultiAgentView steps={steps} isStreaming={isStreaming} />
  return <StaticTimeline steps={steps} isStreaming={isStreaming} thinkingNow={thinkingNow} />
}

export default ThinkingProcess