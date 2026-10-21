/**
 * ============================================================
 * sourcesCitationIndex.test.ts — 引用面板按**后端编号**渲染 (A-4)
 * ============================================================
 *
 * 缺陷 (2026-10-22):
 *   答案里的 [7] 在来源面板上永远找不到 —— 面板只显示 [1]..[5]。
 *   用户点不到依据, 看起来像"编的"。
 *
 *   根因: 前端拿**数组下标**自己编号 (i + 1), 而编号的真相源在后端
 *   (app/retrieval/context_index.py, 允许跳号)。
 *
 * 不变量:
 *   1. ⭐ 编号来自后端下发的 index, 前端**不许**自己编
 *   2. ⭐ 后端没下发 index → 留 undefined (前端不渲染编号), 不是编一个
 *   3. ⭐ 截断条数 hidden 必须搬进 store, 面板要显式告知用户
 *   4. ⭐ ChatWindow 里不许再出现 [i + 1] 式的自造编号
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

vi.mock('@ant-design/x', () => ({ XStream: class {} }))

const { useChatStore } = await import('../src/stores/chat')

const CHAT_WINDOW_SRC = readFileSync(
  join(__dirname, '..', 'src', 'components', 'ChatWindow.tsx'),
  'utf-8',
)

beforeEach(() => {
  useChatStore.setState({ sources: [], sourcesHidden: 0, runId: null })
})

function send(sources: any[], extra: Record<string, unknown> = {}) {
  useChatStore.getState().handleSSEEvent({ type: 'sources', sources, ...extra })
}

describe('chat store · 引用编号 (A-4)', () => {
  it('⭐ 后端下发的 index 原样保留 (不是数组下标)', () => {
    send([
      { title: '网关配置', source: 'vector', score: 0.9, index: 1 },
      { title: '退款说明', source: 'bm25', score: 0.8, index: 7 },
    ])
    const s = useChatStore.getState().sources
    expect(s[0].index).toBe(1)
    // ⭐ 第二条在数组里是下标 1, 但编号必须是 7
    expect(s[1].index).toBe(7)
  })

  it('⭐ 后端没下发 index → undefined (前端不编编号)', () => {
    send([{ title: 'x', source: 'doc', score: 0.5 }])
    expect(useChatStore.getState().sources[0].index).toBeUndefined()
  })

  it('⭐ cited 标记原样保留 (前端用来高亮被引用的那条)', () => {
    send([
      { title: 'a', source: 'doc', score: 0.5, index: 1, cited: true },
      { title: 'b', source: 'doc', score: 0.5, index: 3, cited: false },
    ])
    const s = useChatStore.getState().sources
    expect(s[0].cited).toBe(true)
    expect(s[1].cited).toBe(false)
  })

  it('⭐ hidden 搬进 store (截断必须显式告知用户)', () => {
    send([{ title: 'x', source: 'doc', score: 0.5, index: 1 }], { hidden: 3 })
    expect(useChatStore.getState().sourcesHidden).toBe(3)
  })

  it('hidden 缺失时兜底为 0', () => {
    send([{ title: 'x', source: 'doc', score: 0.5, index: 1 }])
    expect(useChatStore.getState().sourcesHidden).toBe(0)
  })

  it('⭐ thinking_start 清掉来源与截断条数', () => {
    send([{ title: 'x', source: 'doc', score: 1, index: 1 }], { hidden: 3 })
    useChatStore.getState().handleSSEEvent({ type: 'thinking_start' })
    expect(useChatStore.getState().sources).toEqual([])
    expect(useChatStore.getState().sourcesHidden).toBe(0)
  })
})

describe('ChatWindow · 面板不许自造编号 (A-4)', () => {
  it('⭐ 不许再出现 [{i + 1}] 式的数组下标编号', () => {
    expect(CHAT_WINDOW_SRC).not.toMatch(/\[\{\s*i\s*\+\s*1\s*\}\]/)
  })

  it('⭐ 必须渲染后端给的 s.index', () => {
    expect(CHAT_WINDOW_SRC).toContain('s.index')
  })

  it('⭐ 截断时必须显式告知用户 (还有 N 条未展示)', () => {
    expect(CHAT_WINDOW_SRC).toContain('还有')
    expect(CHAT_WINDOW_SRC).toContain('hidden')
  })

  it('⭐ SourcesPanel 必须接住 hidden 入参', () => {
    expect(CHAT_WINDOW_SRC).toMatch(/SourcesPanel[^)]*hidden=/)
  })
})
