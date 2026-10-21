/**
 * TraceRail.tsx — Agent 链路带 (签名元素)
 *
 * ============================================================
 * 为什么这是签名元素
 * ============================================================
 * 这个产品最独特、却最不被看见的能力 —— 9-Agent 调度、五路混合检索、
 * 判定层置信度、安全收敛 —— 原来藏在一个 `1px dashed` 灰色折叠框里,
 * 用户不主动展开就永远看不见。本组件把它提到每条 AI 回答的头部:
 *
 *   收起态: 一行拓扑轨道, 回答一读完就能看到"经过了哪些环节"
 *   展开态: 决策详情 (意图分布 / 派单 / 检索门控 / 安全命中) + 引用来源
 *
 * 它回答三个只有真实 Agent 系统才有权回答的问题:
 *   1. 这个答案经过了哪些环节?      → 轨道节点链
 *   2. 每一环实际干了什么?          → 展开态的 StepDetail
 *   3. 哪些环节是跳过的?            → 节点只按**实际执行路径**渲染
 *
 * ============================================================
 * 三个刻意的设计取舍
 * ============================================================
 * 1. 圆点+连线, 而不是编号圆圈。
 *    后端 STEP_INFO 的 11 个节点是**动态出现**的 (answer_fusion 不一定跑,
 *    diagnostic_gate 只在 HITL 挂起时出现)。圆点链让"这一轮实际走了哪些"
 *    一眼可见; 编号圆圈暗示一个固定的完整流程, 反而误导。
 *
 * 2. 展开后用 1px 细线分隔步骤与来源, 而不是两张卡片。
 *    轨道 + 详情 + 来源构成同一轮回答的三段, 细线把它们串在**同一个
 *    视觉容器**里。用卡片分隔会让来源看起来是另一件事。
 *
 * 3. 实时态用"当前节点脉冲", 不叠骨架屏。
 *    链路带本身就是进度指示器, 再加 spinner 是双重表达。
 *    一次只动一个点, 视线不需要搜索。
 *
 * ============================================================
 * 数据来源: 纯只读 chatStore, 不新增任何 store 字段
 * ============================================================
 * steps / thinkingNow / role / sources 全部来自 useChatStore。
 * **不引入新 store 字段, 不改 SSE 处理链路** —— 后端协议零改动。
 */

import { useState, useEffect, useRef, memo, type ReactNode } from 'react'
import {
  DownOutlined,
  RightOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import type { ThinkingStep, AgentRole, SourceItem } from '../stores/chat'
import { intentTone } from '../theme/semantic'

// ============================================================
// 意图 → 文案 / 色 (与后端 ROLE_MAP 的 6 意图对齐)
// ============================================================

/**
 * ⚠️ 意图文案的**兜底**表, 不是真相源。
 *
 * 真值由后端 SSE 下发（`intent_label`, 来自 DomainProfile）。此前本文件与
 * ThinkingProcess.tsx 各有一份 INTENT_LABEL, 而两者对 troubleshoot 给出
 * 不同中文（"故障排查" / "排障"）—— 同一屏上两个面板对同一个意图显示
 * 不同名字, 用户以为系统前后不一致。
 *
 * 保留这张表只为后端未下发时不至于显示原始英文 id。
 */
const INTENT_LABEL_FALLBACK: Record<string, string> = {
  knowledge: '知识查询',
  business: '业务流程',
  troubleshoot: '故障排查',
  claim: '工单服务',
  transfer: '转人工',
  general: '',
}

// 意图弱色底已收口到 theme/semantic.ts 的 INTENT_TONES (经 intentTone().tint
// 取值, color-mix 表达)。⚠️ 原来这里的 INTENT_TINT 是手写 rgba 三元组, 其中
// knowledge/claim 的 rgba(59,130,246,0.10) 正是被禁的 Tailwind blue-500 的
// 透明形式 —— hex 守卫抓不到它, 语义色统一时一并消灭。

export interface TraceRailProps {
  steps: ThinkingStep[]
  isStreaming: boolean
  thinkingNow: { step: string; label: string; desc: string } | null
  role: AgentRole
  sources: SourceItem[]
  intent?: string
  /** 意图中文名 — 由后端 SSE 下发（DomainProfile）, 优先于本地兜底表 */
  intentLabel?: string
  /** 展开态的内容区 (通常是 ThinkingProcess + SourcesPanel) */
  children?: ReactNode
}

// ============================================================
// 耗时 — 前端估算
// ============================================================
// ⚠️ 后端 SSE **不下发耗时** (_build_step_payload 里没有时间字段),
//   api/traces.py 的 span 耗时是独立接口, 与 SSE 不同步、也拿不到 run 映射。
//   所以这里用 performance.now() 在事件到达时打点, 差值即该步耗时。
//
// ⚠️ 这是**估算值**, 含 SSE 网络抖动, 不参与任何断言、不写入 trace。
//   UI 上用 "~" 前缀 + 弱化色 + 等宽字体, 不制造"精确测量"的暗示。

/** 小于 100ms 显示 ms, 否则显示一位小数的秒 */
function formatElapsed(ms: number): string {
  if (ms < 1000) return `~${Math.max(1, Math.round(ms))}ms`
  return `~${(ms / 1000).toFixed(1)}s`
}

/**
 * 节点时间戳表 — 按 step key 记首次出现时刻。
 * ⚠️ 用 useRef 而不是 state: 这是纯记录, 不该触发重渲染。
 *   steps.length 变化已经会重渲染本组件, 没必要再为计时多来一次。
 */
function useStepTimestamps(steps: ThinkingStep[], isStreaming: boolean): {
  stamps: Map<string, number>
  elapsedMs: number | null
} {
  const stampsRef = useRef<Map<string, number>>(new Map())
  const [, forceTick] = useState(0)

  // 首个 step 到达的时刻 = 这一轮开始的时刻
  const firstStep = steps[0]?.step
  const now = performance.now()

  if (firstStep && !stampsRef.current.has(firstStep)) {
    stampsRef.current.set(firstStep, now)
  }

  // 流式期间耗时在走, 需要一个低频 tick 让 "0.8s" 最终变成 "2.4s"。
  // ⚠️ 1s 一跳而不是每帧 —— 这是个只读文本, 逐帧重渲染整个链路带
  //   会在打字机最忙的时候抢主线程。
  useEffect(() => {
    if (!isStreaming) return
    const t = setInterval(() => forceTick((n) => n + 1), 1000)
    return () => clearInterval(t)
  }, [isStreaming])

  // 一轮结束 / 切会话 (steps 清空) → 丢弃计时, 避免下一轮继承上一轮的起点
  useEffect(() => {
    if (steps.length === 0) stampsRef.current.clear()
  }, [steps.length])

  if (steps.length === 0) return { stamps: stampsRef.current, elapsedMs: null }
  const first = stampsRef.current.get(steps[0].step) ?? now
  return { stamps: stampsRef.current, elapsedMs: now - first }
}

// ============================================================
// 单个节点
// ============================================================

const NODE_SIZE = 6

/**
 * 节点状态 — 不复用 ThinkingStep['status']。
 * ⚠️ store 里的 ThinkingStep.status 被收窄成字面量 'done' (后端只推 done),
 *   但 RailNode 还要渲染 running/failed 两种态 (running 是前端推导的当前态,
 *   failed 是防御性的)。直接用 ThinkingStep['status'] 会让 TS 判定
 *   `status === 'failed'` 永假并报错 —— 收窄带来的假绿, 和 AGENTS.md #11.1
 *   说的"猜错两次说明方法有问题"是同一类问题。
 */
type RailStatus = 'done' | 'running' | 'failed'

const RailNode = memo(function RailNode({
  status,
  isCurrent,
}: {
  status: RailStatus
  isCurrent: boolean
}) {
  // 三态: 当前(蓝+脉冲) / 已完成(实心中性) / 未到达(空心描边)
  const background =
    status === 'failed' ? 'var(--rail-fail)'
    : isCurrent ? 'var(--rail-active)'
    : status === 'done' ? 'var(--rail-dot-done)'
    : 'transparent'
  const border =
    isCurrent || status === 'failed' ? background : 'var(--rail-dot)'

  return (
    <span
      data-testid="rail-node"
      data-state={isCurrent ? 'current' : status}
      className={isCurrent && status !== 'failed' ? 'rail-node-active' : undefined}
      style={{
        width: NODE_SIZE,
        height: NODE_SIZE,
        borderRadius: '50%',
        background,
        border: `1.5px solid ${border}`,
        flexShrink: 0,
        display: 'inline-block',
      }}
    />
  )
})

// ============================================================
// 连接线
// ============================================================

const RailLink = memo(function RailLink({ spent }: { spent: boolean }) {
  return (
    <span
      data-testid="rail-link"
      aria-hidden="true"
      style={{
        width: 14,
        height: 1,
        background: spent ? 'var(--rail-spent)' : 'var(--rail-track)',
        flexShrink: 0,
        display: 'inline-block',
      }}
    />
  )
})

// ============================================================
// 主组件
// ============================================================

export default function TraceRail({
  steps,
  isStreaming,
  thinkingNow,
  role,
  sources,
  intent,
  intentLabel,
  children,
}: TraceRailProps) {
  // ============================================================
  // 展开态状态机 (SPEC antd-x-restyle-spec D6)
  // ============================================================
  // phase 由 ChatWindow 的 isStreaming 推导 (streaming = 正在流式)。
  //
  //   streaming  → 自动展开   (规范「确认｜生成过程」: 生成中让过程可见)
  //   completed  → 自动收起   (规范: 思考细节默认收敛, 答案才是主角)
  //   用户点击   → manualOverride = true, 完成态不再自动收
  //                (用户手动展开后不被自动覆盖, 下一次 phase 跃迁时清除)
  //
  // ⚠️ 这取代了 2026-09-29 的"默认展开"决策 —— 那版解决的是"详情永远不可见",
  //   却把信息过载带回来了: 每条 AI 回答都拖着一块决策面板。D6 两全:
  //   生成中自动展开保证可见性, 完成后自动收起保证答案优先; 用户仍可手动展开。
  //
  // ⚠️ expanded 只描述"当前开不开", manualOverride 用 **ref** 而不是 state:
  //   它只影响"下一次跃迁要不要自动收", 本身不需要触发渲染;
  //   放进 state 反而让 effect 多跑一轮。
  const [expanded, setExpanded] = useState(isStreaming)
  const manualOverrideRef = useRef(false)
  const prevStreamingRef = useRef(isStreaming)

  useEffect(() => {
    if (prevStreamingRef.current === isStreaming) return
    prevStreamingRef.current = isStreaming
    // phase 跃迁消费掉手动覆盖: 用户在流式中手动收起 → 完成时不再自动收
    const override = manualOverrideRef.current
    manualOverrideRef.current = false
    if (isStreaming) {
      setExpanded(true)
    } else if (!override) {
      setExpanded(false)
    }
  }, [isStreaming])

  const { elapsedMs } = useStepTimestamps(steps, isStreaming)

  // 无信息可显示时不留空壳 —— 收起态也要有存在的理由
  if (steps.length === 0 && !isStreaming) return null

  // 当前节点: 后端 reasoning 事件推的"正在跑", 跑完由 step 事件清空
  const currentStepKey = thinkingNow?.step

  // ⚠️ 未到达节点的占位: 流式刚开始、首个 step 还没回来时, 轨道不能是空的,
  //   否则"正在思考"的那一刻界面会突然少一块。用 1 个呼吸点占位。
  const nodes: Array<{ key: string; status: RailStatus; isCurrent: boolean }> =
    steps.length > 0
      ? steps.map((s) => ({
          key: s.step,
          status: s.status as RailStatus,
          isCurrent: s.step === currentStepKey,
        }))
      : [{ key: '__pending__', status: 'running', isCurrent: true }]

  // 用户点击 = 手动接管: 置 override, 本次会话内不再被自动态覆盖
  // (直到下一次 phase 跃迁把它清掉, 见上方 effect)
  const toggle = () => {
    manualOverrideRef.current = true
    setExpanded((v) => !v)
  }

  // ⭐ 键盘可达: role="button" 不配键盘处理等于假按钮
  //   (与 SourcesPanel 里 citation-chip 的处理同一纪律)
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      toggle()
    }
  }

  // 后端下发的文案优先; 未下发才查本地兜底表（见文件顶部说明）
  const intentLabelText = intentLabel
    || (intent ? INTENT_LABEL_FALLBACK[intent] : '')

  // 当前节点的下标: 它之前的连线都已"走过"(--rail-spent), 之后还没走到
  const currentIndex = nodes.findIndex((x) => x.isCurrent)

  return (
    <div style={{ marginBottom: 12 }}>
      {/* ---------- 轨道行 ---------- */}
      <div
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        aria-label={`${role.name} 的处理链路${steps.length} 个环节`}
        onClick={toggle}
        onKeyDown={onKeyDown}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          minHeight: 24,
          cursor: 'pointer',
          userSelect: 'none',
          borderRadius: 'var(--radius-sm)',
        }}
      >
        <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', display: 'flex' }}>
          {expanded ? <DownOutlined /> : <RightOutlined />}
        </span>

        {/* ⭐ 角色身份: 2px 竖条 + 半透明底。
            克制用法 —— 不是整块彩色按钮。竖条用后端 ROLE_MAP 的角色色,
            文字仍走 text token, 保证暗色下的对比度不受浅色色值拖累。 */}
        <span
          data-testid="rail-role"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 5,
            paddingLeft: 6,
            borderLeft: `2px solid ${role.color || 'var(--brand)'}`,
            fontSize: 'var(--text-sm)',
            fontWeight: 500,
            color: 'var(--text-primary)',
          }}
        >
          {role.name}
        </span>

        {intentLabelText && (
          <span
            data-testid="rail-intent"
            style={{
              fontSize: 'var(--text-xs)',
              padding: '1px 6px',
              borderRadius: 'var(--radius-xs)',
              color: 'var(--text-secondary)',
              background: (intent && intentTone(intent).tint) || 'var(--bg-hover)',
              whiteSpace: 'nowrap',
            }}
          >
            {intentLabelText}
          </span>
        )}

        {/* 节点链 */}
        <span
          style={{ display: 'inline-flex', alignItems: 'center', gap: 0, flex: 1, minWidth: 0 }}
        >
          {nodes.map((n, i) => (
            <span key={`${n.key}-${i}`} style={{ display: 'inline-flex', alignItems: 'center' }}>
              {/* 第 i 个节点前面的连线, 在 i === 0 时不存在 */}
              {i > 0 && (
                <RailLink spent={currentIndex === -1 ? i <= nodes.length - 1 : i <= currentIndex} />
              )}
              <RailNode status={n.status} isCurrent={n.isCurrent} />
            </span>
          ))}
        </span>

        {/* 流式态: 一个轻量的"正在处理"提示 (不叠 spinner, 见文件头取舍 3) */}
        {isStreaming && (
          <ThunderboltOutlined
            style={{ fontSize: 'var(--text-xs)', color: 'var(--rail-active)' }}
            aria-label="正在处理"
          />
        )}

        {/* 耗时: 估算值, 等宽 + 弱化 + "~" 前缀, 不制造精确感 */}
        {elapsedMs !== null && !isStreaming && (
          <span
            data-testid="rail-elapsed"
            className="stat-number"
            style={{
              fontSize: 'var(--text-xs)',
              color: 'var(--text-tertiary)',
              whiteSpace: 'nowrap',
            }}
          >
            {formatElapsed(elapsedMs)}
          </span>
        )}
      </div>

      {/* ---------- 展开态 ---------- */}
      {expanded && (
        <div className="rail-expanded" style={{ paddingLeft: 16, marginTop: 8 }}>
          {children}

          {/* 细线: 把步骤详情与引用来源串成同一段回答的组成部分 */}
          {sources.length > 0 && (
        <div className="rail-divider" role="separator" data-testid="rail-divider" />
      )}
        </div>
      )}
    </div>
  )
}
