/**
 * chatStoreSources.test.ts — 引用来源的字段映射
 *
 * ⭐ 这条测试守的是一个"做了功能但完全点不动"的坑:
 *   后端下发 snake_case 的 `doc_id`, 若前端直接透传成 SourceItem,
 *   `s.docId` 恒为 undefined → 来源全部渲染成不可点的纯文本。
 *   没有报错、没有警告, 只是点击毫无反应 —— 极难自查。
 *   所以"doc_id → docId"必须被测试钉住。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'

vi.mock('@ant-design/x', () => ({ XStream: class {} }))

const { useChatStore } = await import('../src/stores/chat')

beforeEach(() => {
  useChatStore.setState({ sources: [] })
})

function send(sources: any[]) {
  useChatStore.getState().handleSSEEvent({ type: 'sources', sources })
}

describe('chat store · sources 字段映射', () => {
  it('⭐ doc_id 正确映射为 docId (跳转依赖它)', () => {
    send([{ title: '冰.pdf', source: 'doc', score: 0.87, doc_id: 'doc_597e783485e0' }])
    expect(useChatStore.getState().sources[0].docId).toBe('doc_597e783485e0')
  })

  it('⭐ 无 doc_id 的来源 (FAQ/图谱/外部源) → docId 为 undefined 而非空串', () => {
    send([
      { title: '支持哪些支付方式', source: 'bm25', score: 0.9, doc_id: '' },
      { title: '实体关系', source: 'graph', score: 0.5 },
    ])
    const s = useChatStore.getState().sources
    expect(s[0].docId).toBeUndefined()
    expect(s[1].docId).toBeUndefined()
  })

  it('title/source/score 原样保留', () => {
    send([{ title: '部署手册.pdf', source: 'doc', score: 0.7777, doc_id: 'd1' }])
    const s = useChatStore.getState().sources[0]
    expect(s.title).toBe('部署手册.pdf')
    expect(s.source).toBe('doc')
    expect(s.score).toBeCloseTo(0.7777)
  })

  it('score 缺失/非数字时兜底为 0 (不让 undefined 进 UI)', () => {
    send([
      { title: 'a', source: 'doc', doc_id: 'd1' },
      { title: 'b', source: 'doc', doc_id: 'd2', score: null },
    ])
    const s = useChatStore.getState().sources
    expect(s[0].score).toBe(0)
    expect(s[1].score).toBe(0)
  })

  it('空 sources 清空列表', () => {
    send([{ title: 'x', source: 'doc', score: 1, doc_id: 'd' }])
    send([])
    expect(useChatStore.getState().sources).toEqual([])
  })

  it('⭐ thinking_start 会清掉上一轮来源 (不残留可点的死链)', () => {
    send([{ title: 'x', source: 'doc', score: 1, doc_id: 'doc_gone' }])
    useChatStore.getState().handleSSEEvent({ type: 'thinking_start' })
    expect(useChatStore.getState().sources).toEqual([])
  })
})
