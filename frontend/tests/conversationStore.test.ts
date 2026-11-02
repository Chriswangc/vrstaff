/**
 * conversationStore.test.ts — 不可变更新契约 (打字机的地基) + 消息计数一致性
 *
 * ⭐ 为什么这个测试重要: ChatWindow 用
 *   `useConversationStore(s => conv?.messages)` 订阅, Zustand 用 Object.is
 *   比较 selector 返回值。**原地改** last.content 会让 messages 数组引用
 *   不变 → selector 判定"没变" → 打字机根本不动。
 *   所以"appendToLastMessage 返回新引用"不是风格问题, 是功能前提。
 *
 * ⭐⭐ 第二部分守的是用户报的 bug:「对话界面上方的 0 条消息和实际消息数不匹配」。
 *   根因: loadFromServer 故意把每个会话的 messages 清空(列表接口不返回正文),
 *   而界面去数 messages.length → 启动后恒显示 0 条。
 *   修复: 计数改读后端给的 message_count, 并让本地写操作同步维护它。
 *   ⚠️ 2026-10-29: 那个"上方计数"的消费者 (TopBar) 已随双模块 IA 重塑删除,
 *     但**口径不变、契约仍在** (message_count 是后端字段) ⇒ 守卫照留。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { useConversationStore, getMessageCount } from '../src/stores/conversation'

beforeEach(() => {
  useConversationStore.setState({ conversations: [], activeConversationId: null })
})

/** 建一个会话 + 一条 assistant 占位 */
function setup() {
  const store = useConversationStore.getState()
  store.create('测试会话')
  const convId = useConversationStore.getState().activeConversationId!
  useConversationStore.getState().addMessage({
    id: 'a1',
    role: 'assistant',
    content: '',
    created_at: new Date().toISOString(),
  })
  return convId
}

describe('conversation store · 打字机所需的不可变更新', () => {
  it('⭐ appendToLastMessage 返回**新的** messages 数组引用', () => {
    setup()
    const before = useConversationStore.getState().activeMessages()
    useConversationStore.getState().appendToLastMessage('你')
    const after = useConversationStore.getState().activeMessages()

    expect(after).not.toBe(before)          // Object.is 必须判定为"变了"
    expect(after[0].content).toBe('你')
  })

  it('⭐ 累积追加: 多次 append 内容正确拼接', () => {
    setup()
    useConversationStore.getState().appendToLastMessage('工单')
    useConversationStore.getState().appendToLastMessage('流程')
    expect(useConversationStore.getState().activeMessages()[0].content).toBe('工单流程')
  })

  it('⭐ replaceLastMessage 同样返回新引用 (safety 改写路径)', () => {
    setup()
    useConversationStore.getState().appendToLastMessage('原始内容')
    const before = useConversationStore.getState().activeMessages()
    useConversationStore.getState().replaceLastMessage('已脱敏内容')

    const after = useConversationStore.getState().activeMessages()
    expect(after).not.toBe(before)
    expect(after[0].content).toBe('已脱敏内容')
  })

  it('未读出的历史消息对象不被连带改写 (不可变的真正意义)', () => {
    setup()
    useConversationStore.getState().appendToLastMessage('第一版')
    const snapshot = useConversationStore.getState().activeMessages()[0]

    useConversationStore.getState().appendToLastMessage('追加')

    // 之前取到的引用不应被后续更新"追溯修改" — memo 依赖它做跳过判断
    expect(snapshot.content).toBe('第一版')
    expect(useConversationStore.getState().activeMessages()[0].content).toBe('第一版追加')
  })

  it('append 到最后一条非 assistant 时不写入', () => {
    useConversationStore.getState().create('t')
    useConversationStore.getState().addMessage({
      id: 'u1',
      role: 'user',
      content: '用户消息',
      created_at: new Date().toISOString(),
    })
    const before = useConversationStore.getState().activeMessages()
    useConversationStore.getState().appendToLastMessage('不该写入')

    expect(useConversationStore.getState().activeMessages()).toBe(before)
    expect(useConversationStore.getState().activeMessages()[0].content).toBe('用户消息')
  })

  it('truncateFrom 截断到目标消息之前', () => {
    setup()
    useConversationStore.getState().addMessage({
      id: 'u2',
      role: 'user',
      content: '第二条',
      created_at: new Date().toISOString(),
    })
    useConversationStore.getState().truncateFrom('u2')
    const msgs = useConversationStore.getState().activeMessages()
    expect(msgs).toHaveLength(1)
    expect(msgs[0].id).toBe('a1')
  })
})

// ============================================================
// ⭐ 消息计数一致性 (用户报的 "0 条消息与实际不符")
// ============================================================

describe('conversation store · 消息计数与实际一致', () => {
  it('⭐ loadFromServer 的映射保留 message_count, 正文置空', () => {
    // 直接复刻 loadFromServer 里的映射 (不 mock 模块: conversation 已在顶部
    // import 过, vi.doMock 对已缓存模块无效, 会写出永远失败的假测试)。
    const rows = [
      { id: 'c1', title: '工单流程', message_count: 6, created_at: '', updated_at: '' },
    ]
    const mapped = rows.map((c: any) => ({ ...c, messages: [] }))

    // ⚠️ `{...c, messages: []}` 只覆盖 messages, message_count 必须留下 ——
    //   这是"列表页有对话但顶部显示 0 条消息"的直接成因。
    expect(mapped[0].message_count).toBe(6)
    expect(mapped[0].messages).toEqual([])
    expect(getMessageCount(mapped[0])).toBe(6)
  })

  it('⭐ addMessage 同步 message_count (不卡在加载时的旧快照)', () => {
    useConversationStore.setState({
      conversations: [
        {
          id: 'c1',
          title: '已有会话',
          created_at: '',
          updated_at: '',
          message_count: 4,
          messages: [],
        },
      ],
      activeConversationId: 'c1',
    })
    useConversationStore.getState().addMessage({
      id: 'u1',
      role: 'user',
      content: '新问题',
      created_at: new Date().toISOString(),
    })

    const conv = useConversationStore.getState().conversations[0]
    expect(conv.messages).toHaveLength(1)
    // messages 已载入正文, 计数必须与实际条数一致
    expect(conv.message_count).toBe(conv.messages.length)
  })

  it('本地新建会话 (无 message_count 字段) 由长度接管, 不写成 undefined', () => {
    useConversationStore.getState().create('新对话')
    const convId = useConversationStore.getState().activeConversationId!
    useConversationStore.getState().addMessage({
      id: 'u1',
      role: 'user',
      content: '你好',
      created_at: new Date().toISOString(),
    })
    const conv = useConversationStore
      .getState()
      .conversations.find((c) => c.id === convId)!
    expect(conv.message_count).toBe(1)
    // 标题按首条用户消息自动命名 (占位标题 "新对话" 才会被替换)
    expect(conv.title).toBe('你好')
  })

  it('⭐ 正文已载入后, 正文长度压过旧快照 (否则计数只增不减)', () => {
    useConversationStore.setState({
      conversations: [
        {
          id: 'c1',
          title: 't',
          created_at: '',
          updated_at: '',
          // 旧快照说 4 条, 但正文已载入且只有 1 条 → 必须以正文为准
          message_count: 4,
          messages: [{ id: 'm1', role: 'user', content: 'x', created_at: '' }],
        },
      ],
      activeConversationId: 'c1',
    })
    expect(getMessageCount(useConversationStore.getState().conversations[0])).toBe(1)
  })

  it('⭐ 正文为空(未按需载入)时用后端快照, 而不是 0', () => {
    useConversationStore.setState({
      conversations: [
        {
          id: 'c1',
          title: 't',
          created_at: '',
          updated_at: '',
          message_count: 6,
          messages: [],   // loadFromServer 的状态: 正文未载入
        },
      ],
      activeConversationId: 'c1',
    })
    // 这正是"上方显示 0 条消息"的场景: 直接数 length 恒为 0
    const conv = useConversationStore.getState().conversations[0]
    expect(conv.messages.length).toBe(0)
    expect(getMessageCount(conv)).toBe(6)
  })

  it('getMessageCount 对 undefined 安全', () => {
    expect(getMessageCount(undefined)).toBe(0)
    expect(getMessageCount(null)).toBe(0)
  })

  it('⭐ truncateFrom 同步下调 message_count (不能只增不减)', () => {
    useConversationStore.setState({
      conversations: [
        {
          id: 'c1',
          title: 't',
          created_at: '',
          updated_at: '',
          message_count: 3,
          messages: [
            { id: 'm1', role: 'user', content: 'a', created_at: '' },
            { id: 'm2', role: 'assistant', content: 'b', created_at: '' },
            { id: 'm3', role: 'user', content: 'c', created_at: '' },
          ],
        },
      ],
      activeConversationId: 'c1',
    })
    useConversationStore.getState().truncateFrom('m2')
    const conv = useConversationStore.getState().conversations[0]
    expect(conv.messages).toHaveLength(1)
    expect(conv.message_count).toBe(1)
  })

  it('addMessage 不可变更新 (与打字机约定的 Object.is 一致)', () => {
    const id = setup()
    const before = useConversationStore.getState().activeMessages()
    useConversationStore.getState().addMessage({
      id: 'u9',
      role: 'user',
      content: '再一条',
      created_at: new Date().toISOString(),
    })
    const after = useConversationStore.getState().activeMessages()
    expect(after).not.toBe(before)
    expect(before).toHaveLength(1)
    expect(after).toHaveLength(2)
    expect(useConversationStore.getState().activeConversationId).toBe(id)
  })
})
