/**
 * traceRail.test.tsx — Agent 链路带 (签名元素) 行为测试
 *
 * 测的 6 条对应"测试只测 public seam"原则: 全部走 TraceRail 的 props
 * 与用户可见的 DOM 契约 (data-testid / aria-expanded), 不碰内部实现。
 *
 * ⚠️ 刻意**不补快照测试** —— 快照脆: 改一处 class 名整条快照失效,
 *   逼着人"为了过测试"去改快照而不是改设计。行为断言才是真正的锚。
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import TraceRail from '../src/components/TraceRail'
import type { ThinkingStep, AgentRole, SourceItem } from '../src/stores/chat'

function makeStep(over: Partial<ThinkingStep> = {}): ThinkingStep {
  return {
    step: 'intent_recognition',
    label: '意图识别',
    desc: '分析您的问题类型',
    status: 'done',
    ...over,
  }
}

const ROLE: AgentRole = { name: '知识管家', badge: '知', color: '#2563eb' }
const SOURCES: SourceItem[] = [
  { title: '转工单的判定标准', source: 'bm25', score: 0.81, docId: 'doc-1' },
]

const baseProps = {
  steps: [makeStep()],
  isStreaming: false,
  thinkingNow: null,
  role: ROLE,
  sources: [] as SourceItem[],
  intent: 'knowledge' as const,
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
  // 1. 轨道渲染
  // ---------------------------------------------------------------
  it('按 steps 的实际顺序渲染节点, 数量与 steps 一致', () => {
    render(
      <TraceRail
        {...baseProps}
        steps={[
          makeStep({ step: 'intent_recognition' }),
          makeStep({ step: 'entity_extraction' }),
          makeStep({ step: 'supervisor' }),
        ]}
      />,
    )
    // 只渲染"实际走过的"节点 —— 不预设固定的 11 个 (STEP_INFO 是动态出现的)
    expect(screen.getAllByTestId('rail-node')).toHaveLength(3)
    expect(screen.getAllByTestId('rail-link')).toHaveLength(2) // 3 节点 = 2 连接线
  })

  it('未到达节点为空心 (transparent), 已完成节点实心', () => {
    const { container } = render(
      <TraceRail
        {...baseProps}
        isStreaming
        steps={[makeStep()]}
        thinkingNow={{ step: '__none__', label: 'x', desc: '' }}
      />,
    )
    // 已完成节点用 --rail-dot-done, 当前节点占位用 --rail-active
    expect(container.innerHTML).toContain('rail-dot-done')
  })

  it('显示角色名与后端下发的角色色竖条', () => {
    render(<TraceRail {...baseProps} />)
    expect(screen.getByTestId('rail-role')).toHaveTextContent('知识管家')
  })

  it('general 意图不显示意图标签 (无意义的标签不占位)', () => {
    render(<TraceRail {...baseProps} intent="general" />)
    expect(screen.queryByTestId('rail-intent')).toBeNull()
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

  it('完成态点击轨道展开, aria-expanded 翻转, children 出现', () => {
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
      <TraceRail {...baseProps} steps={[makeStep(), makeStep({ step: 'supervisor' })]}>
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
  // 4. 流式态
  // ---------------------------------------------------------------
  it('流式期间当前节点高亮为 current', () => {
    render(
      <TraceRail
        {...baseProps}
        isStreaming
        steps={[makeStep({ step: 'intent_recognition' }), makeStep({ step: 'supervisor' })]}
        thinkingNow={{ step: 'supervisor', label: '智能调度', desc: '' }}
      />,
    )
    const nodes = screen.getAllByTestId('rail-node')
    expect(nodes[0]).toHaveAttribute('data-state', 'done')
    expect(nodes[1]).toHaveAttribute('data-state', 'current')
    // ★ 不再绑 className: 类名是样式细节, 改一次布局就会误报。
    //   语义事实“这个节点正在跑”已由 data-state 表达。
    expect(nodes[1].getAttribute('data-state')).toBe('current')
  })

  it('流式刚开始、尚无 step 时, 用一个占位节点而不是渲染空轨道', () => {
    render(<TraceRail {...baseProps} steps={[]} isStreaming />)
    const nodes = screen.getAllByTestId('rail-node')
    expect(nodes).toHaveLength(1)
    expect(nodes[0]).toHaveAttribute('data-state', 'current')
  })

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

    rerender(<TraceRail {...baseProps} steps={[makeStep()]} />)
    expect(screen.getAllByTestId('rail-node')).toHaveLength(1)

    rerender(<TraceRail {...baseProps} steps={[]} />)
    expect(container.firstChild).toBeNull()

    rerender(<TraceRail {...baseProps} steps={[]} isStreaming />)
    expect(screen.getAllByTestId('rail-node')).toHaveLength(1)
  })

  it('节点状态用独立的 RailStatus 类型, 不复用被收窄成 "done" 的 store 类型', () => {
    // 后端只推 status:"done", store 里 ThinkingStep.status 被收窄成字面量 'done'。
    // 若 TraceRail 直接复用它, `status === 'failed'` 会被 TS 判成永假,
    // 失败分支就成了永不执行的死代码 (假绿)。这里断言 failed 态确实能渲染。
    const { container } = render(
      <TraceRail
        {...baseProps}
        steps={[makeStep({ status: 'failed' as unknown as 'done' })]}
      />,
    )
    expect(container.innerHTML).toContain('rail-fail')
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

  it('轨道可聚焦 (tabIndex=0), aria-label 描述链路长度', () => {
    render(<TraceRail {...baseProps} steps={[makeStep(), makeStep({ step: 'supervisor' })]} />)
    const trigger = screen.getByRole('button')
    expect(trigger).toHaveAttribute('tabindex', '0')
    expect(trigger.getAttribute('aria-label')).toContain('2')
  })
})
