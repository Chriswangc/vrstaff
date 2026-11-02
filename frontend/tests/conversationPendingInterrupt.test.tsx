/**
 * conversationPendingInterrupt.test.tsx — D-8 守卫: 挂起追问的会话**不得被自动选中**
 *
 * ⭐⭐⭐ 这条守卫守的是 8-E 浏览器级实测抓到的真缺陷:
 *
 *   后端的 HITL 语义是「pending ⇒ 下一条消息走 Command(resume)」——
 *   也就是**发到这条会话的下一条消息**会被当成「对追问的补充信息」,
 *   而不是新问题。
 *
 *   症状 (浏览器实测, 非推演): 用户问了个排障问题 ⇒ 助手追问 ⇒ 用户没回
 *   ⇒ 用户刷新页面 (前端自动选中了那条挂起会话) ⇒ 切到员工工作台问别的事
 *   ⇒ **那件事被吞了**, 助手重新答那条旧排障问题。
 *
 *   两处叠加:
 *     ① 前端 `loadFromServer` 自动选 `incoming[0]`(最近更新的) ⇒ 挂起会话正是它
 *     ② 后端「下一条消息就是回复」
 *
 *   ⇒ 修法: **自动选中必须避开挂起态的会话**。
 *
 * ⭐ 为什么判据落在纯函数 `pickInitialConversationId` 上:
 *   它是这条修复里**唯一**的判定点 —— 抽成纯函数才能被真正测到
 *   (不必为此把整个 store 拖进 jsdom)。
 *   ⭐ 而"守卫钉的是效果还是机制"这条纪律在这里是反过来的:
 *   光测纯函数不够 —— 还得有一条**接线**断言, 钉住 `loadFromServer`
 *   真的调了它 (否则有人把调用改回 `incoming[0]?.id`, 纯函数照样绿)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import {
  useConversationStore,
  pickInitialConversationId,
  type Conversation,
} from '../src/stores/conversation'
import Sidebar from '../src/components/Sidebar'

const fs = require('node:fs') as typeof import('node:fs')
const path = require('node:path') as typeof import('node:path')

function conv(id: string, pending?: boolean): Conversation {
  return {
    id,
    title: `会话-${id}`,
    created_at: '',
    updated_at: '',
    messages: [],
    ...(pending === undefined ? {} : { pending_interrupt: pending }),
  }
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  useConversationStore.setState({ conversations: [], activeConversationId: null })
})

// ============================================================
// 核心判定点: 纯函数
// ============================================================

describe('pickInitialConversationId · 挂起态不得被自动选中 (D-8)', () => {
  it('⭐ 首选最近更新的那条, 只要它不是挂起态', () => {
    expect(pickInitialConversationId(null, [conv('a'), conv('b')])).toBe('a')
  })

  it('⭐⭐ 队首是挂起态时, 跳过它选下一条 (这就是缺陷本身)', () => {
    // 挂起会话按 updated_at 降序排在**第一位** —— 这正是被自动选中的原因。
    expect(pickInitialConversationId(null, [conv('pending', true), conv('normal')])).toBe(
      'normal',
    )
  })

  it('⭐⭐ 队首挂起 + 第二条也挂起 ⇒ 选第三条', () => {
    expect(
      pickInitialConversationId(null, [conv('p1', true), conv('p2', true), conv('ok')]),
    ).toBe('ok')
  })

  it('⭐⭐ 全都是挂起态 ⇒ 返回 null (**不**退回第一条)', () => {
    // 退回第一条 = 把"吞消息"的坑重新打开。
    // null ⇒ 发送流程会**新建**一条会话 (stores/chat.ts::sendMessage),
    //         新会话没有挂起态 ⇒ 提问不会被吞。
    expect(pickInitialConversationId(null, [conv('p1', true), conv('p2', true)])).toBeNull()
  })

  it('已经有选中项时不动它 (用户正在看的那条不该被换走)', () => {
    expect(
      pickInitialConversationId('already', [conv('pending', true), conv('other')]),
    ).toBe('already')
  })

  it('空列表 ⇒ null', () => {
    expect(pickInitialConversationId(null, [])).toBeNull()
  })

  it('pending_interrupt 缺省 (undefined) 视为**不是**挂起态', () => {
    // 后端旧数据/别的来源可能不带这个字段 ⇒ 缺省必须当"正常",
    // 否则老会话会集体"消失" (界面上一条都选不出来)。
    expect(pickInitialConversationId(null, [conv('a'), conv('b', false)])).toBe('a')
  })
})

// ============================================================
// 接线: store 必须真的调这个纯函数
// ============================================================

describe('conversation store · 自动选中的接线 (D-8)', () => {
  it('⭐⭐ loadFromServer 用 pickInitialConversationId, 不再直接取 incoming[0]', () => {
    const src = fs.readFileSync(
      path.join(__dirname, '..', 'src', 'stores', 'conversation.ts'),
      'utf-8',
    )
    expect(src, 'loadFromServer 必须走 pickInitialConversationId').toMatch(
      /activeConversationId:\s*pickInitialConversationId\(/,
    )
    // ⭐ 反向断言: 旧的写法必须**不再出现**。
    //   只断言"有调用"不够 —— 有人可以两个都写, 或者把调用放在
    //   永远走不到的分支里。
    expect(src, '不得再出现 incoming[0]?.id 这种无条件自动选中').not.toMatch(
      /incoming\[0\]\?\.id/,
    )
  })

  it('⭐ setPending 置位/清零 (侧栏徽标要立刻跟着变)', () => {
    useConversationStore.setState({
      conversations: [conv('c1'), conv('c2')],
      activeConversationId: 'c1',
    })
    useConversationStore.getState().setPending('c2', true)
    expect(useConversationStore.getState().conversations.find((c) => c.id === 'c2')!
      .pending_interrupt).toBe(true)
    expect(useConversationStore.getState().conversations.find((c) => c.id === 'c1')!
      .pending_interrupt).toBeFalsy()

    useConversationStore.getState().setPending('c2', false)
    expect(useConversationStore.getState().conversations.find((c) => c.id === 'c2')!
      .pending_interrupt).toBe(false)
  })

  it('setPending 对空 id 不炸 (SSE 事件可能不带 conversation_id)', () => {
    useConversationStore.setState({ conversations: [conv('c1')] })
    expect(() => useConversationStore.getState().setPending('', true)).not.toThrow()
  })
})

// ============================================================
// 界面: 挂起态必须**可见** (徽标 + 提示条)
// ============================================================

describe('Sidebar · 挂起追问的可见性 (D-8)', () => {
  it('⭐⭐ 挂起的会话带「等你补充」徽标', () => {
    render(
      <Sidebar
        conversations={[conv('p1', true), conv('ok')]}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onCreate={vi.fn()}
      />,
    )
    expect(screen.getByText('等你补充')).toBeInTheDocument()
  })

  it('⭐ 没有挂起会话时不显示提示条 (不制造噪音)', () => {
    render(
      <Sidebar
        conversations={[conv('ok')]}
        activeId={null}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onCreate={vi.fn()}
      />,
    )
    expect(screen.queryByTestId('conversation-pending-banner')).toBeNull()
  })

  it('⭐⭐ 提示条点一下 → 跳到那条挂起会话 (可执行, 不是纯装饰)', () => {
    const onSelect = vi.fn()
    render(
      <Sidebar
        conversations={[conv('p1', true)]}
        activeId={null}
        onSelect={onSelect}
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onCreate={vi.fn()}
      />,
    )
    const banner = screen.getByTestId('conversation-pending-banner')
    banner.click()
    expect(onSelect).toHaveBeenCalledWith('p1')
  })
})
