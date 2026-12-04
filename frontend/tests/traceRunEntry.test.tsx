/**
 * ============================================================
 * traceRunEntry.test.tsx — 「查看本次 trace」入口 + 引用质量大盘
 *   (B-6 前端 / B-5 前端)
 * ============================================================
 *
 * B-6 不变量:
 *   1. ⭐ done 事件必须把 run_id 搬进 store —— 前端拿不到它,
 *      /api/traces/{run_id} 这个端点就永远零消费者 (库里明明有数据)
 *   2. ⭐ 下一轮开始必须清掉上一轮的 run_id (否则入口指向上一轮)
 *   3. ⭐ ChatWindow 必须真的渲染入口与抽屉 (不只是 store 里有这个字段)
 *
 * B-5 不变量:
 *   4. ⭐ 没数据显示 "—" 而不是 0% —— "没测过"与"测过且没有幻觉"
 *      在数据上完全一样, 显示 0% 是在替后端下一个没有依据的结论
 *   5. ⭐ 比率不在前端算 (后端已算好)
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

vi.mock('@ant-design/x', () => ({ XStream: class {} }))

const { useChatStore } = await import('../src/stores/chat')
const { formatRate, hallucinationTone } = await import(
  '../src/components/CitationQualityPanel'
)

const CHAT_WINDOW_SRC = readFileSync(
  join(__dirname, '..', 'src', 'components', 'ChatWindow.tsx'),
  'utf-8',
)
const TRACES_API_SRC = readFileSync(
  join(__dirname, '..', 'src', 'api', 'traces.ts'),
  'utf-8',
)

beforeEach(() => {
  useChatStore.setState({ runId: null, sources: [], sourcesHidden: 0 })
})

describe('chat store · run_id (B-6)', () => {
  it('⭐ done 事件把 run_id 搬进 store', () => {
    useChatStore.getState().handleSSEEvent({ type: 'done', run_id: 'run_abc123' })
    expect(useChatStore.getState().runId).toBe('run_abc123')
  })

  it('done 事件没有 run_id → null (不编一个)', () => {
    useChatStore.getState().handleSSEEvent({ type: 'done' })
    expect(useChatStore.getState().runId).toBeNull()
  })

  it('⭐ 下一轮 thinking_start 清掉上一轮的 run_id', () => {
    useChatStore.getState().handleSSEEvent({ type: 'done', run_id: 'run_old' })
    useChatStore.getState().handleSSEEvent({ type: 'thinking_start' })
    expect(useChatStore.getState().runId).toBeNull()
  })
})

describe('ChatWindow · 入口真的接上了 (B-6)', () => {
  it('⭐ 必须渲染 TraceRunDrawer', () => {
    expect(CHAT_WINDOW_SRC).toContain('TraceRunDrawer')
    expect(CHAT_WINDOW_SRC).toMatch(/<TraceRunDrawer/)
  })

  it('⭐ 必须有「查看 trace」入口按钮', () => {
    expect(CHAT_WINDOW_SRC).toContain('查看 trace')
  })

  it('⭐ 入口的数据源是 store 里的 runId', () => {
    expect(CHAT_WINDOW_SRC).toMatch(/runId=\{runId \|\| ''\}/)
  })

  it('⭐ api 层必须有 getTraceRun (否则抽屉点了查不到)', () => {
    expect(TRACES_API_SRC).toContain('getTraceRun')
    expect(TRACES_API_SRC).toContain('/traces/')
  })
})

describe('引用质量大盘 · 口径不许撒谎 (B-5)', () => {
  it('⭐ null → "—" 而不是 0%', () => {
    expect(formatRate(null)).toBe('—')
    expect(formatRate(undefined)).toBe('—')
  })

  it('⭐ 0 是真的 0% (有分母时)', () => {
    expect(formatRate(0)).toBe('0.0%')
    expect(formatRate(0.25)).toBe('25.0%')
    expect(formatRate(1)).toBe('100.0%')
  })

  it('⭐ NaN 也显示 "—" (不显示 NaN%)', () => {
    expect(formatRate(NaN)).toBe('—')
  })

  it('⭐ 没数据时幻觉率不上色 (不谎报"正常")', () => {
    expect(hallucinationTone(null)).toBe('var(--text-tertiary)')
    expect(hallucinationTone(0)).toBe('var(--success)')
    expect(hallucinationTone(0.3)).toBe('var(--danger)')
  })
})
