/**
 * chat store — 思考过程事件处理测试
 *
 * 覆盖本次新增的 reasoning(动态单行)与 step 详情透传:
 *  - reasoning 只保留最新一条, 不堆积
 *  - 对应节点的 step 事件到达后, 单行指示被清空并交给步骤面板
 *  - step.data 的判定详情(置信度/分布/a2a/门控/护栏)原样保留
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'

// ⚠️ chat store 顶层 import 了 @ant-design/x(XStream), 而 @ant-design/x 内部会
//   引 antd, antd 的 theme/useToken.js 用了**相对**的 directory import
//   (`../version`) —— 那种导入由 Node 的 ESM 加载器解析, 绕过 vite 的
//   resolve.alias 与 deps.inline, 任何 vitest 配置都拦不住。
//   本文件测的 handleSSEEvent 是纯状态逻辑, 不碰 XStream, 所以直接 mock 掉。
vi.mock('@ant-design/x', () => ({ XStream: class {} }))

const { useChatStore } = await import('../src/stores/chat')

const reset = () => {
  useChatStore.setState({
    thinkingSteps: [],
    thinkingNow: null,
    sources: [],
  })
}

describe('chat store · reasoning 动态单行', () => {
  beforeEach(reset)

  it('thinking_start 清空单行与步骤', () => {
    useChatStore.setState({ thinkingNow: { step: 'x', label: 'X', desc: '' } })
    useChatStore.getState().handleSSEEvent({ type: 'thinking_start' })
    expect(useChatStore.getState().thinkingNow).toBeNull()
    expect(useChatStore.getState().thinkingSteps).toHaveLength(0)
  })

  it('reasoning 事件写入单行', () => {
    useChatStore.getState().handleSSEEvent({
      type: 'reasoning',
      step: 'intent_recognition',
      label: '意图识别',
      desc: '分析您的问题类型',
    })
    expect(useChatStore.getState().thinkingNow).toEqual({
      step: 'intent_recognition',
      label: '意图识别',
      desc: '分析您的问题类型',
    })
  })

  it('⭐ 连续 reasoning 只保留最新一条(单行, 不堆积)', () => {
    const h = useChatStore.getState().handleSSEEvent
    h({ type: 'reasoning', step: 'intent_recognition', label: '意图识别', desc: '' })
    h({ type: 'reasoning', step: 'entity_extraction', label: '信息提取', desc: '' })
    h({ type: 'reasoning', step: 'supervisor', label: '智能调度', desc: '' })
    expect(useChatStore.getState().thinkingNow?.step).toBe('supervisor')
  })

  it('对应节点的 step 到达后单行被清空', () => {
    const h = useChatStore.getState().handleSSEEvent
    h({ type: 'reasoning', step: 'supervisor', label: '智能调度', desc: '' })
    h({ type: 'step', step: 'supervisor', label: '智能调度', desc: '', data: {} })
    expect(useChatStore.getState().thinkingNow).toBeNull()
  })

  it('非当前节点的 step 不会误清单行', () => {
    const h = useChatStore.getState().handleSSEEvent
    h({ type: 'reasoning', step: 'supervisor', label: '智能调度', desc: '' })
    // 乱序到达的前一个节点的 step 不该把当前单行清掉
    h({ type: 'step', step: 'entity_extraction', label: '信息提取', desc: '', data: {} })
    expect(useChatStore.getState().thinkingNow?.step).toBe('supervisor')
  })
})

describe('chat store · 判定详情透传', () => {
  beforeEach(reset)

  it('意图识别的来源/置信度/分布原样进 step.data', () => {
    const probs = { business: 0.94, knowledge: 0.05, troubleshoot: 0.01 }
    useChatStore.getState().handleSSEEvent({
      type: 'step',
      step: 'intent_recognition',
      label: '意图识别',
      desc: '分析您的问题类型',
      data: { intent: 'business', source: 'decision', confidence: 0.93, probabilities: probs },
    })
    const s = useChatStore.getState().thinkingSteps[0]
    expect(s.data?.source).toBe('decision')
    expect(s.data?.confidence).toBeCloseTo(0.93)
    expect(Object.keys(s.data?.probabilities ?? {})).toHaveLength(3)
  })

  it('a2a 派单去向与工具建议透传', () => {
    useChatStore.getState().handleSSEEvent({
      type: 'step',
      step: 'supervisor',
      label: '智能调度',
      desc: '',
      data: {
        kind: 'a2a',
        from_agent: '智能调度',
        to_agent: 'IT 工程师',
        tool_suggestion: { tool: 'search_code_tool', confidence: 0.88, trusted: true },
      },
    })
    const s = useChatStore.getState().thinkingSteps[0]
    expect(s.data?.to_agent).toBe('IT 工程师')
    expect(s.data?.tool_suggestion?.trusted).toBe(true)
  })

  it('段落门控统计透传', () => {
    useChatStore.getState().handleSSEEvent({
      type: 'step',
      step: 'knowledge_agent',
      label: '知识检索',
      desc: '',
      data: { result_count: 5, judgment_gate: { include: 3, drop: 2, unscored: 0 } },
    })
    expect(useChatStore.getState().thinkingSteps[0].data?.judgment_gate?.include).toBe(3)
  })

  it('护栏判定透传', () => {
    useChatStore.getState().handleSSEEvent({
      type: 'step',
      step: 'safety_compliance',
      label: '安全审核',
      desc: '',
      data: {
        disclaimer: true,
        guardrail: { action: 'block', severity: 2.3, available: true },
      },
    })
    expect(useChatStore.getState().thinkingSteps[0].data?.guardrail?.action).toBe('block')
  })
})

/**
 * role 事件必须透传 color (链路带的角色身份依赖它)
 *
 * ⚠️ 后端 ROLE_MAP 的每个角色都备了 color, `role` 事件也一直在下发
 *   data.color —— 但前端此前只取 name/badge 把它丢了。
 *   后果是"功能做了但数据没用上", 且**不会报任何错**: 链路带拿不到颜色,
 *   6 个角色只能共用一个品牌蓝, 看不出是谁在答。
 */
describe('chat store · role 事件的 color 透传', () => {
  beforeEach(reset)

  it('保留后端下发的 name / badge / color', () => {
    useChatStore.getState().handleSSEEvent({
      type: 'role',
      role: '业务专家',
      badge: '业',
      color: '#0891b2',
    })
    const role = useChatStore.getState().currentRole
    expect(role.name).toBe('业务专家')
    expect(role.badge).toBe('业')
    expect(role.color).toBe('#0891b2')
  })

  it('后端未下发 color 时 color 为 undefined, 不应崩也不应造默认值', () => {
    useChatStore.getState().handleSSEEvent({ type: 'role', role: '小助手', badge: '助' })
    const role = useChatStore.getState().currentRole
    expect(role.color).toBeUndefined()
  })
})