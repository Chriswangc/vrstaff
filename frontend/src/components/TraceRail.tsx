/**
 * TraceRail.tsx — 回答上方的「本轮做了什么」折叠条
 *
 * ============================================================
 * 为什么它是签名元素
 * ============================================================
 * 这个产品最独特、却最不被看见的能力 —— 工具调用、五路混合检索、安全收敛
 * —— 原来藏在一个 `1px dashed` 灰色折叠框里, 用户不主动展开就永远看不见。
 * 本组件把它提到每条 AI 回答的头部:
 *
 *   收起态: 一行摘要「用了 N 个工具 · ~X.Xs」
 *   展开态: 工具活动行 (ToolActivityList) + 引用来源
 *
 * ⭐⭐ 2026-12-09 视觉重构 (批次 1b):
 *   收起态此前是**圆点轨道 + 角色徽标 + 意图徽标**:
 *     · 圆点链按 step 事件渲染 ⇒ 一次工具调用推两条事件 (tool_call + tool_result),
 *       轨道上就是两个点 —— 它表达的是"事件条数", 不是"做了几件事";
 *     · 角色徽标写死展示名「小助手」(role 事件早已退役, 没有任何事件会写它);
 *     · 意图徽标读 `data.intent`, 而后端**永不下发**这个键 ⇒ 永不渲染。
 *   ⇒ 三者都是"看起来有信息、其实没有"的装饰。改为一行摘要, 真正的信息
 *     放进展开态的工具行里 (那里每个字都来自后端真的下发的字段)。
 *
 * ============================================================
 * 三个刻意的设计取舍
 * ============================================================
 *
 * 1. 摘要只说**事实**: 工具个数 + 估算耗时。
 *    不写"思考过程 (N 步)"—— N 是事件条数, 与用户理解的事不对应。
 *
 * 2. 展开后用 1px 细线分隔工具活动与引用来源, 而不是两张卡片。
 *    细线把它们串在**同一个视觉容器**里; 用卡片分隔会让来源看起来是另一件事。
 *
 * 3. 实时态不叠 spinner。
 *    工具行里"进行中"的那一行自带转圈 (它是进度指示器), 摘要行再放一个
 *    就是双重表达。
 *
 * ============================================================
 * 数据来源: 纯只读 chatStore, 不新增任何 store 字段
 * ============================================================
 * steps / thinkingNow / role / sources 全部来自 useChatStore。
 * **不引入新 store 字段, 不改 SSE 处理链路** —— 后端协议零改动。
 */

import { useState, useEffect, useRef, type ReactNode } from 'react'
import { DownOutlined, RightOutlined } from '@ant-design/icons'
import type { ThinkingStep, AgentRole, SourceItem } from '../stores/chat'
import { mergeToolActivity } from './ToolActivityList'

export interface TraceRailProps {
  steps: ThinkingStep[]
  isStreaming: boolean
  thinkingNow: { step: string; label: string; desc: string } | null
  role: AgentRole
  sources: SourceItem[]
  /** 展开态的内容区 (通常是 ThinkingProcess + SourcesPanel) */
  children?: ReactNode
}

// ============================================================
// 耗时 — 前端估算
// ============================================================
// ⚠️ 后端 SSE **不下发**整轮耗时 (step 事件里的 ms 是单个工具的),
//   api/traces.py 的 span 耗时是独立接口, 与 SSE 不同步、也拿不到 run 映射。
//   所以这里用 performance.now() 在事件到达时打点, 差值即这一轮的墙钟耗时。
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
// 主组件
// ============================================================

export default function TraceRail({
  steps,
  isStreaming,
  role,
  sources,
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

  // 摘要里的工具个数 = **合并后**的行数 (一次调用一行), 不是 step 事件条数
  const rows = mergeToolActivity(steps, isStreaming)

  // 无信息可显示时不留空壳 —— 收起态也要有存在的理由
  if (steps.length === 0 && !isStreaming) return null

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

  const summaryText =
    rows.length === 0 ? '正在处理…' : `用了 ${rows.length} 个工具`

  return (
    <div className="chat-rail-body">
      {/* ---------- 摘要行 ---------- */}
      <div
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        aria-label={`${role.name} 的处理链路 · ${summaryText}`}
        onClick={toggle}
        onKeyDown={onKeyDown}
        className="chat-rail-item"
      >
        <span className="chat-rail-expand-icon">
          {expanded ? <DownOutlined /> : <RightOutlined />}
        </span>

        <span className="chat-rail-summary">{summaryText}</span>

        {/* 耗时: 估算值, 等宽 + 弱化 + "~" 前缀, 不制造精确感 */}
        {elapsedMs !== null && !isStreaming && (
          <span
            data-testid="rail-elapsed"
            className="stat-number chat-rail-elapsed"
          >
            {formatElapsed(elapsedMs)}
          </span>
        )}
      </div>

      {/* ---------- 展开态 ---------- */}
      {expanded && (
        <div className="rail-expanded">
          {children}

          {/* 细线: 把工具活动与引用来源串成同一段回答的组成部分 */}
          {sources.length > 0 && (
            <div className="rail-divider" role="separator" data-testid="rail-divider" />
          )}
        </div>
      )}
    </div>
  )
}
