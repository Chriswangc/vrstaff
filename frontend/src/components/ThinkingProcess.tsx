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
import { Tooltip, Empty } from 'antd'
import { ThoughtChain } from '@ant-design/x'
// ThoughtChainItem 类型未从包根导出, 从模块路径取 (1.6.1)
import type { ThoughtChainItem } from '@ant-design/x/es/thought-chain'
import { EmployeeAvatar } from './EmployeeAvatar'
import SemanticTag from './SemanticTag'
import { INTENT_TONES, intentTone } from '../theme/semantic'
import { cssVars } from '../theme/cssVars'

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
  // ⚠️ 浅色主题下"次级面/凹陷面"是 bg-hover 而不是 bg-subtle ——
  //   bg-subtle 现在是白, 拿它当底等于没有底 (见 styles/tokens.css 文件头纪律 2)。
  subtle: 'var(--bg-hover)',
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

/**
 * 门控/护栏结果的语义色 (semantic.ts 的判定域色)。
 * ⚠️ 原来这里是 antd 预设色名 ('green'/'gold'/'default') —— 预设为亮色调校,
 *   且与 semantic.ts 的任务状态/风险档映射各说各话。现在统一走 token。
 */
const GATE_TONES: Record<string, string> = {
  include: 'var(--success)',
  conflicting_evidence: 'var(--warning)',
  pass: 'var(--success)',
  review: 'var(--warning)',
  block: 'var(--danger)',
  drop: 'var(--text-tertiary)',
  unscored: 'var(--text-tertiary)',
  unavailable: 'var(--text-tertiary)',
}

function gateTone(key: string | undefined): string {
  return (key && GATE_TONES[key]) || 'var(--text-tertiary)'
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

// 意图徽标的颜色映射已收口到 theme/semantic.ts 的 INTENT_TONES (经 intentTone()
// 取值)。组件本地不再留第二份"意图 → 颜色"表 —— 那曾是同一意图在链路带与
// 思考面板颜色不同的根因。

/**
 * a2a 派单卡的角色徽标兜底(与 INTENT_LABEL_FALLBACK 同一待遇: 只在后端
 * 未下发时垫一下, 真相源是 DomainProfile 的 RoleSpec.badge)。键是**节点名**
 * (supervisor step 的 data.decision), 不是意图 id。
 */
const NODE_BADGE_FALLBACK: Record<string, string> = {
  knowledge_agent: '知',
  business_agent: '业',
  troubleshooting: '技',
  claim_agent: '单',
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
  if (status === 'running') return <ClockCircleOutlined className="fe-icon-clock" style={cssVars({ '--fe-color': COLORS.warning })} spin />
  if (status === 'failed') return <CloseCircleOutlined className="fe-icon-close" style={cssVars({ '--fe-color': COLORS.failed })} />
  return <CheckCircleOutlined className="fe-icon-check" style={cssVars({ '--fe-color': COLORS.success })} />
}

// ============================================================
// 模式 1: static(时间线列表 + 每步可展开详情)
// ============================================================

/** 概率条 — 展示判定模型给的分布, 0~1 映射到宽度 */
function ProbBar({ label, value, highlight }: { label: string; value: number; highlight?: boolean }) {
  return (
    <div style={probRowStyle}>
      <span className="tp-box tp-box--mw-76-c-secondary fe-weight" style={cssVars({ '--fe-weight': highlight ? 600 : 400 })}>{label}</span>
      <div style={probTrackStyle}>
        <div
          className="tp-box-h tp-box-h--h-full-br-3-tr-width-d2s-ease fe-bg fe-width" style={cssVars({ '--fe-width': `${Math.max(0, Math.min(1, value)) * 100}%`, '--fe-bg': highlight ? COLORS.primary : COLORS.muted })}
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
  // ⭐ 不用 antd Tooltip: 5.22 之前 Tooltip 内部走 findDOMNode (React 18 deprecation),
  //   改为 title 属性原生 hover 提示 —— 零运行时开销, 不依赖 Tooltip 的 RC 实现。
  const tip = isDecision ? '判定模型 (System One) 高置信接管' : '回落到 DeepSeek 结构化分类'
  return (
    // violet = 判定模型的专属色相 (semantic.ts 的 --accent-violet 语义)
    <SemanticTag
      tone={isDecision ? 'var(--accent-violet)' : 'var(--text-tertiary)'}
      className="fe-tag-mini"
      title={tip}
    >
      {isDecision ? 'Jev 判定' : 'DeepSeek'}
    </SemanticTag>
  )
}

// ============================================================
// 派单/转交流动条 (动画样式在 tokens.css 的 .dispatch-*)
// ============================================================
// "谁把活交给了谁"的一眼可见: from 卡片 ─ 流动点 ─ to 卡片。
// 员工分支的真实转交(名册员工, 带拟人头像)与通用对话的 a2a 派单
// (抽象角色, 带角色徽标)共用同一条视觉语言 —— 但身份语义绝不混用:
// 员工卡只渲染 step.data 里的名册身份, 角色卡只渲染 agent_label。

function DispatchStrip({ from, to }: { from: React.ReactNode; to: React.ReactNode }) {
  return (
    <div className="dispatch-strip" data-testid="dispatch-strip">
      <span className="dispatch-card">{from}</span>
      <span className="dispatch-flow" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      <span className="dispatch-card dispatch-card-to" data-testid="dispatch-to">
        {to}
      </span>
    </div>
  )
}

/** 员工卡内容: 拟人头像 + 名册姓名 + 岗位 */
function EmployeeChip({ data, size = 20 }: { data: Record<string, any>; size?: number }) {
  const id = String(data.avatar || data.employee_id || '')
  const name = String(data.display_name || data.employee_id || '')
  return (
    <>
      <EmployeeAvatar employeeId={id} size={size} title={name} />
      <b className="tp-text tp-text--fw-600">{name}</b>
      {data.title ? (
        <span className="fe-color" style={cssVars({ '--fe-color': COLORS.muted })}>{String(data.title)}</span>
      ) : null}
    </>
  )
}

/** 在 index 之前找最近一个带员工身份的 step(转交条 from 侧的数据源) */
function findPrevEmployee(steps: ThinkingStep[], index: number): Record<string, any> | null {
  for (let i = index - 1; i >= 0; i--) {
    const d = steps[i]?.data
    if (d?.employee_id) return d
  }
  return null
}

/**
 * 每一步的专属详情。
 * ⭐ 这块是本次改造的重点: 原来只显示 label + desc(一个标签一行),
 *   现在把该环节的**决策依据**摊开 —— 意图的置信度与完整分布、
 *   a2a 的派单去向(动画)、员工分支的名册真身与转交链、检索门控的
 *   路由计数、安全层的护栏判定。
 */
function StepDetail({
  step,
  steps,
  index,
}: {
  step: ThinkingStep
  steps: ThinkingStep[]
  index: number
}) {
  const d = step.data || {}

  // ---- 员工派单: 意图识别 ─▶ 名册员工 (转交动画主舞台) ----
  if (d.kind === 'dispatch') {
    return (
      <div style={detailBoxStyle}>
        <DispatchStrip
          from={<span className="tp-text-c tp-text-c--c-secondary">意图识别</span>}
          to={<EmployeeChip data={d} />}
        />
      </div>
    )
  }

  // ---- 员工受理: 名册真身卡 (头像 + 姓名 + 工作态) ----
  if (d.kind === 'employee') {
    return (
      <div style={detailBoxStyle}>
        <div className="tp-block tp-block--d-flex-ai-center-g-8-mw-0">
          <EmployeeAvatar
            employeeId={String(d.avatar || d.employee_id || '')}
            size={28}
            title={String(d.display_name || d.employee_id || '')}
          />
          <div className="tp-box-mw tp-box-mw--mw-0">
            <div className="tp-text-fs tp-text-fs--fs-sm-fw-600-c-primary">
              {String(d.display_name || d.employee_id)}
              {d.title ? (
                <span className="tp-box-fw tp-box-fw--fw-400-ml-6 fe-color" style={cssVars({ '--fe-color': COLORS.muted })}>
                  {String(d.title)}
                </span>
              ) : null}
            </div>
            <div className="tp-box-fs tp-box-fs--fs-xs-mt-2 fe-color" style={cssVars({ '--fe-color': COLORS.muted })}>
              {d.status === 'busy' ? '正在处理 · 工作中' : '受理处理中'}
            </div>
          </div>
        </div>
      </div>
    )
  }

  // ---- 员工转交: 员工A ─▶ 员工B; 被拒时如实显示"仍由原员工处理" ----
  //  from 侧数据 = 转交步之前最近一个带员工身份的 step(派单/受理都行)。
  //  被拒时 HandoffAgent 原样回写 current_employee → prev 与 to 相同,
  //  此时不再画"A ─▶ A"的假动作, 改成单卡 + 原因。
  if (d.kind === 'handoff') {
    const prev = findPrevEmployee(steps, index)
    const rejected = d.handoff_rejected_reason ? String(d.handoff_rejected_reason) : ''
    if (rejected || !prev || prev.employee_id === d.employee_id) {
      return (
        <div style={detailBoxStyle}>
          <div className="dispatch-strip">
            <span className="dispatch-card">
              <EmployeeChip data={d} />
            </span>
            {rejected ? (
              <span className="tp-text-fs-2 tp-text-fs-2--fs-xs fe-color" style={cssVars({ '--fe-color': COLORS.warning })}>
                转交未成（{rejected}），仍由本岗位处理
              </span>
            ) : null}
          </div>
        </div>
      )
    }
    return (
      <div style={detailBoxStyle}>
        <DispatchStrip from={<EmployeeChip data={prev} />} to={<EmployeeChip data={d} />} />
      </div>
    )
  }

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
          <div className="tp-box-mt tp-box-mt--mt-4">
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

  // ---- a2a: 调度去向(动画) + 判定式工具建议 ----
  //  ⚠️ 通用对话的派单目标是抽象客服角色(知识管家/业务专家…, 来自
  //    DomainProfile 的 agent_label), 不是员工名册里的数字员工 —— 两个
  //    维度刻意正交。这里只做视觉升级(流动条), 不冒名员工。
  if (step.step === 'supervisor' && d.kind === 'a2a') {
    const ts = d.tool_suggestion || {}
    const badge = NODE_BADGE_FALLBACK[String(d.decision || '')] || ''
    return (
      <div style={detailBoxStyle}>
        <DispatchStrip
          from={<span className="tp-text-c tp-text-c--c-secondary">智能调度</span>}
          to={
            <>
              {badge && (
                <span
                  aria-hidden="true"
                  className="tp-block-w tp-block-w--w-16-h-16-br-50pct-bg-brand-soft-c-brand-text-fs-108av8"
                >
                  {badge}
                </span>
              )}
              <b className="tp-text tp-text--fw-600">{String(d.to_agent)}</b>
            </>
          }
        />
        {ts.tool && (
          <>
            <DetailRow k="判定建议工具" v={<SemanticTag tone="var(--accent-violet)">{ts.tool}</SemanticTag>} />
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
                  <SemanticTag
                    tone={ts.trusted ? 'var(--success)' : 'var(--warning)'}
                    className="fe-tag-mini"
                  >
                    {ts.trusted ? '可采信(仅建议)' : '低于门限'}
                  </SemanticTag>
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
        <div className="tp-box-mt tp-box-mt--mt-4">
          <div style={detailKeyStyle}>判定段落门控</div>
          {Object.entries(g).map(([k, v]) => (
            <DetailRow key={k} k={GATE_LABELS[k] || k} v={<SemanticTag tone={gateTone(k)}>{String(v)}</SemanticTag>} />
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
              {d.disclaimer ? <SemanticTag tone="var(--brand-text)" className="fe-tag-tiny">信息声明</SemanticTag> : null}
              {d.masked ? <SemanticTag tone="var(--warning)" className="fe-tag-tiny">敏感脱敏</SemanticTag> : null}
              {d.transfer ? <SemanticTag tone="var(--danger)" className="fe-tag-tiny">建议转人工</SemanticTag> : null}
              {!d.disclaimer && !d.masked && !d.transfer ? '无命中' : null}
            </span>
          }
        />
        {gr && (
          <DetailRow
            k="判定护栏"
            v={
              <>
                <SemanticTag tone={gateTone(gr.action)}>{GATE_LABELS[gr.action] || gr.action}</SemanticTag>
                <span className="tp-box-ml tp-box-ml--ml-6-c-muted-fs-11">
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
            <SemanticTag key={e} tone="var(--accent-cyan)" className="fe-tag-tiny">{e}</SemanticTag>
          ))}
        />
      </div>
    )
  }

  return null
}

// ============================================================
// 模式 1: static — ThoughtChain 外壳 (D5, SPEC Phase 4-2)
// ============================================================
// thinkingSteps → ThoughtChainItem 映射:
//   title       = 员工小头像(若有) + 标签 (单行, 由 ThoughtChain 省略保护)
//   description = 描述 + 意图徽标 + 检索条数 (后端下发的 intent_label 优先)
//   status      = 进行中 pending / 失败 error / 已完成 success
//   content     = StepDetail 富内容原样嵌入 (ProbBar/DispatchStrip/员工卡/
//                 检索门控/安全护栏), 零功能损失
//
// ⚠️ D5 兜底开关: ThoughtChain 的视觉 (间距/连接线/内容盒) 若与设计系统
//   冲突且无法用 styles 校平, 置 false 退回自绘 StaticTimeline —— 一个
//   布尔常量, 不阻塞其余 Phase。StaticTimeline 保留在下方。
const USE_THOUGHT_CHAIN = true

/** content-box 默认自带卡片底 + 边框, 与 StepDetail 自己的 detailBox 叠套;
    校平成透明, 让 StepDetail 的样式做主。 */
const CHAIN_CONTENT_STYLE: React.CSSProperties = {
  padding: 0,
  background: 'transparent',
  border: 'none',
  maxWidth: '100%',
}

function stepsToChainItems(
  steps: ThinkingStep[],
  isStreaming?: boolean,
  thinkingNow?: ThinkingProcessProps['thinkingNow'],
): ThoughtChainItem[] {
  return steps.map((s, i) => {
    const detail = StepDetail({ step: s, steps, index: i }) as React.ReactNode
    // 进行中判定: reasoning 事件指向该步, 或是流式中的最后一步
    const isPending =
      thinkingNow?.step === s.step || (isStreaming && i === steps.length - 1)
    return {
      key: `${s.step}-${i}`,
      title: (
        <span className="tp-row tp-row--d-inline-flex-ai-center-g-6">
          {/* 员工分支的名册真身: 行内小头像让"是谁在处理"在链路层面直接可见 */}
          {s.data?.avatar && s.data?.display_name && (
            <EmployeeAvatar
              employeeId={String(s.data.avatar)}
              size={16}
              title={String(s.data.display_name)}
            />
          )}
          {s.label}
        </span>
      ),
      description: (
        <span className="tp-row-fw2 tp-row-fw2--d-inline-flex-ai-center-g-6-fw2-wrap">
          {s.desc && <span style={stepDescStyle}>{s.desc}</span>}
          {/* 意图徽标 — 文案优先用后端下发的 intent_label, 兜底才查本地表;
              颜色统一走 semantic.ts 的 INTENT_TONES (与链路带同一出处) */}
          {s.data?.intent && (
            <SemanticTag tone={intentTone(s.data.intent).color} style={miniTagStyle}>
              {s.data.intent_label || INTENT_LABEL_FALLBACK[s.data.intent] || s.data.intent}
            </SemanticTag>
          )}
          {/* 检索条数 */}
          {s.data?.result_count !== undefined && (
            <SemanticTag
              tone={s.data.result_count > 0 ? 'var(--success)' : 'var(--text-tertiary)'}
              style={miniTagStyle}
            >
              {s.data.result_count} 条
            </SemanticTag>
          )}
        </span>
      ),
      status: isPending ? 'pending' : s.status === 'failed' ? 'error' : 'success',
      content: detail,
    }
  })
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
  if (USE_THOUGHT_CHAIN) {
    return (
      <div style={containerStyle}>
        <div style={headerStyle}>
          思考过程 ({steps.length} 步)
          {isStreaming && thinkingNow && (
            <SemanticTag tone="var(--brand-text)" className="fe-tag-end">
              正在 {thinkingNow.label}
            </SemanticTag>
          )}
        </div>
        {/* size="small": 思考详情是内嵌信息, 不是页面主角 */}
        <ThoughtChain
          items={stepsToChainItems(steps, isStreaming, thinkingNow)}
          size="small"
          styles={{ itemContent: CHAIN_CONTENT_STYLE }}
        />
      </div>
    )
  }
  // ---------- 自绘 fallback (USE_THOUGHT_CHAIN=false 时启用) ----------
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        思考过程 ({steps.length} 步)
        {isStreaming && thinkingNow && (
          <SemanticTag tone="var(--brand-text)" className="fe-tag-end">
            正在 {thinkingNow.label}
          </SemanticTag>
        )}
      </div>
      {steps.map((s, i) => {
        const detail = StepDetail({ step: s, steps, index: i }) as React.ReactNode
        return (
          <div key={i} style={stepBlockStyle}>
            <div style={stepRowStyle}>
              <span style={stepIndexStyle}>{i + 1}.</span>
              <StatusIcon status={s.status} />
              {/* 员工分支的名册真身: 行内小头像让"是谁在处理"在时间线
                  层面直接可见, 不必展开详情 */}
              {s.data?.avatar && s.data?.display_name && (
                <EmployeeAvatar
                  employeeId={String(s.data.avatar)}
                  size={20}
                  title={String(s.data.display_name)}
                />
              )}
              <span className="tp-text-c-2 tp-text-c-2--fw-600-c-primary">{s.label}</span>
              {s.desc && <span style={stepDescStyle}>· {s.desc}</span>}
              {/* 意图徽标 — 合并前内联在 ChatWindow 里, 单一真相源后挪到这里。
                  文案优先用后端下发的 intent_label, 兜底才查本地表;
                  颜色统一走 semantic.ts 的 INTENT_TONES (与链路带同一出处)。 */}
              {s.data?.intent && (
                <SemanticTag tone={intentTone(s.data.intent).color} style={miniTagStyle}>
                  {s.data.intent_label || INTENT_LABEL_FALLBACK[s.data.intent] || s.data.intent}
                </SemanticTag>
              )}
              {/* 检索条数 */}
              {s.data?.result_count !== undefined && (
                <SemanticTag
                  tone={s.data.result_count > 0 ? 'var(--success)' : 'var(--text-tertiary)'}
                  style={miniTagStyle}
                >
                  {s.data.result_count} 条
                </SemanticTag>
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
        <div key={i} className="tp-box-ml-2 tp-box-ml-2--ml-12-p-6px-10px fe-border-left" style={cssVars({ '--fe-border-left': `2px solid ${COLORS.primary}` })}>
          <div className="tp-row-d tp-row-d--d-flex-ai-center-g-6">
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
            <span className="tp-text tp-text--fw-600">{s.label}</span>
            {s.data?.tool_name && (
              <Tooltip title="工具调用">
                <SemanticTag tone="var(--accent-violet)">{s.data.tool_name}</SemanticTag>
              </Tooltip>
            )}
          </div>
          <div className="tp-box-mt-2 tp-box-mt-2--mt-4-fs-xs-c-muted">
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
      <div className="tp-block-g tp-block-g--d-flex-g-12-mt-8">
        {/* 左侧 Plan */}
        <div className="tp-block-fx tp-block-fx--fx-0-0-40pct-pr-12 fe-border-right" style={cssVars({ '--fe-border-right': `1px solid ${COLORS.border}` })}>
          <div style={subHeaderStyle}>计划</div>
          {planSteps.map((s, i) => (
            <div key={i} className="tp-block-p tp-block-p--p-4px-0-d-flex-g-6-ai-center">
              <SemanticTag tone="var(--brand-text)">{i + 1}</SemanticTag>
              <span>{s.label}</span>
            </div>
          ))}
        </div>
        {/* 右侧 执行日志 */}
        <div className="tp-row-fx tp-row-fx--fx-1">
          <div style={subHeaderStyle}>▶ 执行日志</div>
          {executeSteps.length === 0 ? (
            <Empty description="等待执行" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            executeSteps.map((s, i) => (
              <div key={i} className="tp-box-p tp-box-p--p-4px-0-fs-12">
                <StatusIcon status={s.status} />
                <span className="tp-box-ml-3 tp-box-ml-3--ml-6">{s.desc}</span>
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
        <div key={i} className="tp-box-p-2 tp-box-p-2--p-6px-10px fe-border-left" style={cssVars({ '--fe-border-left': `3px solid ${COLORS.primary}` })}>
          <SemanticTag tone="var(--accent-violet)">v{i + 1}</SemanticTag>
          <span className="tp-box-ml-3 tp-box-ml-3--ml-6">{s.label}</span>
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
      <div className="tp-block-g-2 tp-block-g-2--d-flex-g-4-ai-center-fw2-wrap-mt-8">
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
// 模式 6: multi_agent(树形 Supervisor 调度)
// ============================================================

function MultiAgentView({ steps }: ThinkingProcessProps) {
  return (
    <div style={containerStyle}>
      <div style={headerStyle}>
        <ApartmentOutlined /> Multi-Agent Supervisor 调度 ({steps.length} 步)
      </div>
      <div className="tp-box-mt-3 tp-box-mt-3--mt-8">
        {steps.map((s, i) => (
          <div key={i} className="tp-box-p-3 tp-box-p-3--p-4px-0-ml-12">
            <span className="fe-color" style={cssVars({ '--fe-color': COLORS.primary })}>├─</span>
            <span className="tp-box-ml-4 tp-box-ml-4--ml-6-fw-600">{s.label}</span>
            {s.data?.sub_agents && (
              <div className="tp-box-ml-5 tp-box-ml-5--ml-24-mt-4">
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
// 通用样式
// ============================================================
// ⚠️ 容器刻意**没有**边框和底色了。
//   原来是一个 `1px dashed` + 灰底的独立盒子, 视觉上等于"这块信息是外挂的、
//   可折叠的、不重要"。现在思考详情是 TraceRail 展开态的**内容区**,
//   外框由链路带提供 —— 虚线盒与链路带首尾相接, 变成两个套在一起的框。
const containerStyle: React.CSSProperties = {
  padding: '2px 0',
  marginBottom: 10,
  fontSize: 'var(--text-sm)',
}

const headerStyle: React.CSSProperties = {
  fontSize: 'var(--text-xs)',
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
  fontSize: 'var(--text-xs)',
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
  fontSize: 'var(--text-xs)',
  lineHeight: '14px',
  padding: '0 4px',
}

const stepDescStyle: React.CSSProperties = {
  color: 'var(--text-tertiary)',
  fontSize: 'var(--text-xs)',
  marginLeft: 2,
}

const detailBoxStyle: React.CSSProperties = {
  marginTop: 4,
  marginLeft: 22,
  padding: '6px 8px',
  borderLeft: `2px solid ${COLORS.primary}`,
  // ⚠️ 浅色下凹陷面用 bg-hover —— bg-subtle 是白, 白卡上白底等于没底
  background: 'var(--bg-hover)',
  borderRadius: 'var(--radius-lg)',
  fontSize: 'var(--text-xs)',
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
  fontSize: 'var(--text-xs)',
  marginTop: 2,
  lineHeight: 1.4,
}

const streamingBoxStyle: React.CSSProperties = {
  padding: '8px 12px',
  background: COLORS.subtle,
  border: `1px dashed ${COLORS.border}`,
  borderRadius: 'var(--radius-lg)',
  color: 'var(--text-tertiary)',
  fontSize: 'var(--text-sm)',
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