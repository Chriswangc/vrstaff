/**
 * ============================================================
 * ToolActivityList.tsx — 工具活动行 (对话回答上方的"它做了什么")
 * ============================================================
 *
 * 级别: L4 前端
 * 对应 SPEC: 规约决策 11 —— step 事件载荷 `{stage, name, detail, ms}`
 * 设计思路:
 *   后端一次工具调用会推**两条** step（`tool_call` + `tool_result`）。
 *   旧面板把它们当成两个独立"思考步骤"渲染 ⇒「思考过程 (4 步)」其实只是
 *   2 个工具，而圆点轨道 + 卡片式步骤链正是"通用 AI 聊天"的样板长相。
 *
 *   本组件按**工具名**把两条事件合并成**一行**:
 *     调用中(转圈) → 完成(勾) / 失败(叉)，
 *   行的三段是 16px 图标槽 + 等宽工具名 + 次要色 detail(单行省略) + 等宽耗时。
 *
 * 抽象映射: ToolActivityRow = **一次工具调用**，不是一条 SSE 事件。
 * 运行方式: 纯渲染组件（无自身状态），由 ThinkingProcess(static) 渲染。
 *
 * ⭐ 三条"不猜"纪律:
 *   1. 耗时缺失 ⇒ **不显示**耗时（不写 0ms，也不写 "~0ms"）。
 *   2. detail 为空 ⇒ 显示"完成"而不是空白（空白会被读成"卡住了"）。
 *   3. 失败只在 detail 以 `[TOOL_ERROR]` 开头时判失败 —— 那是后端
 *      `graph.py` 写进 content 的字面标记，`_summarize_result` 只截前 80 字
 *      ⇒ 标记一定保留。除此之外不猜（未知工具那条 detail 是"未知工具"，
 *      没有标记 ⇒ 判完成，这是如实的：调用确实返回了）。
 */

import {
  CheckOutlined,
  CloseCircleOutlined,
  LoadingOutlined,
} from '@ant-design/icons'

/** 一条 step 事件里本组件真正需要的字段（结构化子集，兼容两种 ThinkingStep）。 */
export interface ToolActivityStep {
  step: string
  label: string
  desc: string
  data?: Record<string, any>
}

export interface ToolActivityListProps {
  steps: ReadonlyArray<ToolActivityStep>
  /** 一轮是否还在流式中 —— 决定"没等到结果"的行算进行中还是已结束 */
  isStreaming?: boolean
  /** 后端 reasoning 事件推的"正在跑"单行指示 */
  thinkingNow?: { step: string; label: string; desc: string } | null
}

export type ToolActivityStatus = 'running' | 'done' | 'failed'

export interface ToolActivityRow {
  key: string
  /** 工具名（后端 data.name；缺失时回落到 step 的 label） */
  name: string
  /** 参数/结果摘要（后端 data.detail） */
  detail: string
  /** 耗时；后端没给就是 null ⇒ 不显示 */
  ms: number | null
  status: ToolActivityStatus
}

/** 后端写进工具结果 content 的失败标记（见 kernel/graph.py 的 [TOOL_ERROR]）。 */
const TOOL_ERROR_MARK = '[TOOL_ERROR]'

/**
 * 把 step 事件流合并成"一次调用一行"。
 *
 * ⭐ 纯函数：不落 store、不改后端协议，只在渲染期做一次 reduce。
 * ⭐ 合并键是**工具名**（后端 tool_call / tool_result 用同一个 name）。
 */
export function mergeToolActivity(
  steps: ReadonlyArray<ToolActivityStep>,
  isStreaming = false,
): ToolActivityRow[] {
  const rows: ToolActivityRow[] = []
  const pending = new Map<string, ToolActivityRow>()

  steps.forEach((s, i) => {
    const d = (s.data ?? {}) as Record<string, any>
    const stage = typeof d.stage === 'string' ? d.stage : ''
    const name = (typeof d.name === 'string' && d.name) || s.label || '工具'
    const detail = typeof d.detail === 'string' ? d.detail : (s.desc ?? '')
    const ms = typeof d.ms === 'number' ? d.ms : null

    if (stage === 'tool_result') {
      const open = pending.get(name)
      const status: ToolActivityStatus = detail.startsWith(TOOL_ERROR_MARK) ? 'failed' : 'done'
      if (open) {
        // ⭐ 配对成功: 结果覆盖调用时的参数摘要，耗时取结果那条的
        open.detail = detail
        open.ms = ms
        open.status = status
        pending.delete(name)
        return
      }
      // 没等到配对的调用（事件乱序/丢了一条）⇒ 独立成行，不并进别的行
      rows.push({ key: `${i}-${name}`, name, detail, ms, status })
      return
    }

    const row: ToolActivityRow = {
      key: `${i}-${name}`,
      name,
      detail,
      ms: null,
      status: 'running',
    }
    rows.push(row)
    if (stage === 'tool_call') {
      pending.set(name, row)
    } else if (!(isStreaming && i === steps.length - 1)) {
      // ⭐ 未知 stage：不编造语义，也不占"进行中" —— 只有它正好是流式中的
      //   最后一条时才按"正在跑"显示（与旧面板的当前步判定同一口径）。
      row.status = 'done'
    }
  })

  // ⭐ 一轮结束仍在 pending 的行不再是"进行中"（例: ask_user 挂起时后端
  //   不会推 tool_result）。这里只把状态从"进行中"降为"已结束"，
  //   **不猜**它是成功还是失败。
  if (!isStreaming) {
    for (const row of pending.values()) row.status = 'done'
  }

  return rows
}

/** 耗时文案：<1000ms 用毫秒，否则一位小数的秒。 */
export function formatToolElapsed(ms: number): string {
  if (ms < 1000) return `${Math.max(0, Math.round(ms))}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

function StatusIcon({ status }: { status: ToolActivityStatus }) {
  if (status === 'running') return <LoadingOutlined className="chat-tool-icon-spin" spin />
  if (status === 'failed') return <CloseCircleOutlined className="chat-tool-icon-failed" />
  return <CheckOutlined className="chat-tool-icon-done" />
}

export default function ToolActivityList({
  steps,
  isStreaming,
  thinkingNow,
}: ToolActivityListProps) {
  const rows = mergeToolActivity(steps, isStreaming)

  if (rows.length === 0) {
    // 没有工具活动但还在流式 ⇒ 单行"正在…"（不留空壳，也不显示 0 行）
    if (!isStreaming) return null
    return (
      <div className="chat-tool-now" data-testid="tool-now">
        <span className="chat-tool-icon">
          <LoadingOutlined className="chat-tool-icon-spin" spin />
        </span>
        <span className="chat-tool-now-text">
          {thinkingNow?.label ? `正在 ${thinkingNow.label}` : '正在思考…'}
        </span>
      </div>
    )
  }

  return (
    <div className="chat-tool-list" data-testid="tool-list">
      {rows.map((r) => (
        <div
          key={r.key}
          className="chat-tool-row"
          data-testid="tool-row"
          data-status={r.status}
        >
          <span className="chat-tool-icon">
            <StatusIcon status={r.status} />
          </span>
          <span className="chat-tool-name">{r.name}</span>
          <span className="chat-tool-detail" title={r.detail}>
            {r.detail || (r.status === 'running' ? '调用中…' : '完成')}
          </span>
          {r.ms !== null && <span className="chat-tool-ms">{formatToolElapsed(r.ms)}</span>}
        </div>
      ))}
    </div>
  )
}
