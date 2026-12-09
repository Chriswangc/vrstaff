/**
 * traceRail.test.tsx — Agent 链路带 (签名元素) 行为测试
 *
 * 测的是"用户看得见的契约": props → 摘要文案 / 展开态 / aria / data-testid,
 * 不碰内部实现。
 *
 * ⚠️ 刻意**不补快照测试** —— 快照脆: 改一处 class 名整条快照失效,
 *   逼着人"为了过测试"去改快照而不是改设计。行为断言才是真正的锚。
 *
 * ⭐⭐ 2026-12-09 视觉重构 (批次 1b) 改了什么:
 *   收起态从「圆点轨道 + 角色徽标 + 意图徽标」改成**一行摘要**
 *   「用了 N 个工具 · ~X.Xs」。因此:
 *     · 原先按 step 条数断言节点数的用例**语义错了** —— 一次工具调用推两条
 *       事件, 轨道上是两个点, 表达的是"事件条数"而不是"做了几件事";
 *     · 角色徽标展示的是写死的展示名, role 事件早已退役, 没有任何事件会写它;
 *     · 意图徽标读 `data.intent`, 而后端**永不下发**这个键 ⇒ 永不渲染。
 *   ⇒ 现在断言的是**合并后的工具行数**, 并留一条"不许回退"的用例。
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import TraceRail from '../src/components/TraceRail'
import type { ThinkingStep, AgentRole, SourceItem } from '../src/stores/chat'

/** 后端一次工具调用推的两条 step (见 kernel/graph.py)。 */
function toolCall(name: string, detail = ''): ThinkingStep {
  return { step: 'tools', label: name, desc: '', status: 'done', data: { stage: 'tool_call', name, detail } }
}
function toolResult(name: string, detail = '', ms?: number): ThinkingStep {
  return {
    step: 'tools',
    label: name,
    desc: '',
    status: 'done',
    data: { stage: 'tool_result', name, detail, ...(ms === undefined ? {} : { ms }) },
  }
}

const ROLE: AgentRole = { name: '知识管家', badge: '知', color: '#2563eb' }
const SOURCES: SourceItem[] = [
  { title: '转工单的判定标准', source: 'bm25', score: 0.81, docId: 'doc-1' },
]

const baseProps = {
  steps: [toolCall('knowledge_search', '查询: 报销流程')],
  isStreaming: false,
  thinkingNow: null,
  role: ROLE,
  sources: [] as SourceItem[],
}

describe('TraceRail', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
  })

  // ---------------------------------------------------------------
  // 1. 摘要行 — 说事实, 不说装饰
  // ---------------------------------------------------------------
  it('摘要按**合并后的工具行数**计数 (两条 step = 一次调用 = 1 个工具)', () => {
    render(
      <TraceRail
        {...baseProps}
        steps={[
          toolCall('knowledge_search', '查询: 报销流程'),
          toolResult('knowledge_search', '命中 3 篇', 820),
        ]}
      />,
    )
    // ⭐ 这是重构的核心语义: 轨道按事件条数画, 摘要按"做了几件事"说
    expect(screen.getByRole('button')).toHaveTextContent('用了 1 个工具')
  })

  it('两个工具 ⇒ 摘要说 2 个', () => {
    render(
      <TraceRail
        {...baseProps}
        steps={[
          toolCall('knowledge_search'),
          toolResult('knowledge_search', 'ok', 100),
          toolCall('graph_query'),
          toolResult('graph_query', 'ok', 50),
        ]}
      />,
    )
    expect(screen.getByRole('button')).toHaveTextContent('用了 2 个工具')
  })

  it('⭐ 不许回退: 不再渲染圆点轨道 / 角色徽标 / 意图徽标', () => {
    render(<TraceRail {...baseProps} />)
    expect(screen.queryByTestId('rail-node')).toBeNull()
    expect(screen.queryByTestId('rail-link')).toBeNull()
    expect(screen.queryByTestId('rail-role')).toBeNull()
    expect(screen.queryByTestId('rail-intent')).toBeNull()
  })

  it('⭐ 摘要不写"思考过程 (N 步)" —— N 是事件条数, 与用户理解的事不对应', () => {
    render(<TraceRail {...baseProps} />)
    expect(screen.getByRole('button').textContent).not.toMatch(/思考过程/)
  })

  // ---------------------------------------------------------------
  // 2. 展开 / 收起 (D6 状态机: 流式自动展开 · 完成自动收起 · 手动优先)
  // ---------------------------------------------------------------
  it('完成态挂载默认收起 (规范: 思考细节默认收敛)', () => {
    // D6 取代了 2026-09-29 的"默认展开": 生成中自动展开保证可见性,
    // 完成后自动收起让答案优先; 用户可手动展开 (见下方 override 测试)。
    render(
      <TraceRail {...baseProps}>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    expect(screen.queryByTestId('detail')).toBeNull()
    expect(screen.getByRole('button')).toHaveAttribute('aria-expanded', 'false')
  })

  it('流式挂载默认展开 (生成中让过程可见)', () => {
    render(
      <TraceRail {...baseProps} isStreaming>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    expect(screen.getByTestId('detail')).toBeInTheDocument()
    expect(screen.getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  })

  it('完成态点击摘要行展开, aria-expanded 翻转, children 出现', () => {
    render(
      <TraceRail {...baseProps}>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByTestId('detail')).toBeInTheDocument()
    expect(screen.getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  })

  it('再次点击收起', () => {
    render(
      <TraceRail {...baseProps}>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    const trigger = screen.getByRole('button')
    fireEvent.click(trigger)
    fireEvent.click(trigger)
    expect(screen.queryByTestId('detail')).toBeNull()
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
  })

  it('D6: 流式中手动收起, 完成后不被自动展开覆盖', () => {
    const { rerender } = render(
      <TraceRail {...baseProps} isStreaming>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    const trigger = screen.getByRole('button')
    // 流式中手动收起 (manualOverride = true)
    fireEvent.click(trigger)
    expect(screen.queryByTestId('detail')).toBeNull()
    // streaming → completed 跃迁: override 生效, 不自动收/开
    rerender(
      <TraceRail {...baseProps} isStreaming={false}>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    expect(screen.queryByTestId('detail')).toBeNull()
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
  })

  it('D6: 流式中手动收起完成态保持, 但下一轮流式重新自动展开', () => {
    const { rerender } = render(
      <TraceRail {...baseProps} isStreaming>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    const trigger = screen.getByRole('button')
    fireEvent.click(trigger) // 手动收起
    rerender(<TraceRail {...baseProps} isStreaming={false}>
      <div data-testid="detail">决策详情</div>
    </TraceRail>)
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    // 下一轮: completed → streaming 跃迁, 自动展开
    rerender(<TraceRail {...baseProps} isStreaming>
      <div data-testid="detail">决策详情</div>
    </TraceRail>)
    expect(screen.getByTestId('detail')).toBeInTheDocument()
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
  })

  it('D6: 完成态手动展开后, 不会被后续渲染收回', () => {
    const { rerender } = render(
      <TraceRail {...baseProps}>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    const trigger = screen.getByRole('button')
    fireEvent.click(trigger) // 手动展开 (override = true)
    // isStreaming 引用未变 (false → false) 不触发跃迁, 重渲染保持展开
    rerender(
      <TraceRail {...baseProps} steps={[toolCall('knowledge_search'), toolCall('graph_query')]}>
        <div data-testid="detail">决策详情</div>
      </TraceRail>,
    )
    expect(screen.getByTestId('detail')).toBeInTheDocument()
  })

  // ---------------------------------------------------------------
  // 3. 来源联动
  // ---------------------------------------------------------------
  it('展开且有来源时, 渲染分隔细线', () => {
    render(
      <TraceRail {...baseProps} sources={SOURCES}>
        <div>详情</div>
      </TraceRail>,
    )
    fireEvent.click(screen.getByRole('button')) // 完成态默认收起, 先展开
    expect(document.querySelector('[data-testid="rail-divider"]')).not.toBeNull()
  })

  it('无来源时不渲染分隔细线 (不为不存在的东西留位置)', () => {
    render(
      <TraceRail {...baseProps} sources={[]}>
        <div>详情</div>
      </TraceRail>,
    )
    // 收起态下展开区整个不存在, 细线自然也不存在
    expect(document.querySelector('[data-testid="rail-divider"]')).toBeNull()
  })

  // ---------------------------------------------------------------
  // 4. 流式态与耗时
  // ---------------------------------------------------------------
  it('流式期间不显示耗时 (数字还在跑, 显示会每秒跳动)', () => {
    render(<TraceRail {...baseProps} isStreaming />)
    expect(screen.queryByTestId('rail-elapsed')).toBeNull()
  })

  it('生成结束后显示估算耗时, 且带 "~" 前缀表明非精确测量', () => {
    render(<TraceRail {...baseProps} />)
    const el = screen.getByTestId('rail-elapsed')
    expect(el.textContent).toMatch(/^~\d/) // ~240ms 或 ~1.2s
  })

  // ---------------------------------------------------------------
  // 5. 边界
  // ---------------------------------------------------------------
  it('steps 为空且非流式 → 不渲染 (无信息可显示, 不留空壳)', () => {
    const { container } = render(<TraceRail {...baseProps} steps={[]} isStreaming={false} />)
    expect(container.firstChild).toBeNull()
  })

  /**
   * ⭐ 防"hooks 在提前 return 之后"这类崩溃。
   *   App.tsx 曾把 useEffect 写在一句早返回后面, 未登录时不注册、
   *   登录后才注册, React 直接抛 "Rendered more hooks than during the
   *   previous render" 整页白屏 —— 症状与真正的逻辑错误毫无关联。
   *   TraceRail 同样有"无步骤就不渲染"的早返回分支, 用这个测试锁住:
   *   在有/无步骤之间来回切换, 不能炸。
   */
  it('在"有步骤"与"无步骤"之间来回切换不会抛 (hooks 顺序恒定)', () => {
    const { rerender, container } = render(<TraceRail {...baseProps} steps={[]} />)
    expect(container.firstChild).toBeNull()

    rerender(<TraceRail {...baseProps} steps={[toolCall('knowledge_search')]} />)
    expect(screen.getByRole('button')).toBeInTheDocument()

    rerender(<TraceRail {...baseProps} steps={[]} />)
    expect(container.firstChild).toBeNull()

    rerender(<TraceRail {...baseProps} steps={[]} isStreaming />)
    expect(screen.getByRole('button')).toBeInTheDocument()
  })

  // ---------------------------------------------------------------
  // 6. 无障碍 — 键盘可达
  // ---------------------------------------------------------------
  it('Enter / Space 也能切换展开 (role=button 不配键盘处理等于假按钮)', () => {
    render(
      <TraceRail {...baseProps}>
        <div data-testid="detail">详情</div>
      </TraceRail>,
    )
    const trigger = screen.getByRole('button')

    // 完成态默认收起, 所以第一次按键是**展开**
    fireEvent.keyDown(trigger, { key: 'Enter' })
    expect(screen.getByTestId('detail')).toBeInTheDocument()

    fireEvent.keyDown(trigger, { key: ' ' })
    expect(screen.queryByTestId('detail')).toBeNull()
  })

  it('摘要行可聚焦 (tabIndex=0), aria-label 说清是谁的处理链路 + 工具数', () => {
    render(
      <TraceRail
        {...baseProps}
        steps={[toolCall('knowledge_search'), toolResult('knowledge_search', 'ok', 10)]}
      />,
    )
    const trigger = screen.getByRole('button')
    expect(trigger).toHaveAttribute('tabindex', '0')
    const label = trigger.getAttribute('aria-label') ?? ''
    expect(label).toContain('知识管家')
    expect(label).toContain('的处理链路')
    expect(label).toContain('1 个工具')
  })
})
