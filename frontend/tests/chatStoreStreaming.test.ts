/**
 * chatStore 流式生命周期测试
 *
 * ⭐ 这组测试守的是打字机接入后最容易回归的三处:
 *
 *  1. token 必须走缓冲, 不能直写 —— 直写就没有打字机效果
 *  2. replace(安全层改写) 必须**先丢缓冲** —— 否则缓冲里改写前的 token
 *     会在新内容后面继续冒出来, 正文变成两段拼接的乱码
 *  3. 流结束后不能立刻置 isStreaming=false —— 缓冲里还有字没放完,
 *     提前收尾表现为"生成完了却又突然多出一大段字"
 *
 * 用静态检查 + 状态行为双保险: 前两条用真实状态驱动, 第三条用结构断言。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

// ⚠️ chat store 顶层 import 了 @ant-design/x(XStream), 其内部 antd 的
//   directory import 绕过 vitest 的 alias, 任何配置都拦不住 (见
//   chatStoreThinking.test.ts 的说明)。本文件只测纯状态逻辑, 直接 mock。
vi.mock('@ant-design/x', () => ({ XStream: class {} }))

const { useChatStore } = await import('../src/stores/chat')
const { useConversationStore } = await import('../src/stores/conversation')

const chatSrc = readFileSync(resolve(__dirname, '../src/stores/chat.ts'), 'utf-8')

beforeEach(() => {
  useConversationStore.setState({ conversations: [], activeConversationId: null })
  useChatStore.setState({
    isStreaming: false,
    error: null,
    thinkingSteps: [],
    thinkingNow: null,
    sources: [],
    transfer: null,
  })
})

/** 建一个会话 + assistant 占位 */
function setup() {
  useConversationStore.getState().create('t')
  useConversationStore.getState().addMessage({
    id: 'a1',
    role: 'assistant',
    content: '',
    created_at: new Date().toISOString(),
  })
}

describe('chat store · token 不直写缓冲', () => {
  it('无缓冲时 token 回退到直写 (保证不丢字)', () => {
    setup()
    useChatStore.getState().handleSSEEvent({ type: 'token', content: '工单' })
    useChatStore.getState().handleSSEEvent({ type: 'token', content: '流程' })
    expect(useConversationStore.getState().activeMessages()[0].content).toBe('工单流程')
  })

  it('⭐ sendMessage 确实创建了缓冲 (而不是裸跑 token)', () => {
    // 结构性保证: 建缓冲 + end 收尾 + 出错时先处理缓冲
    expect(chatSrc).toContain('activeBuffer = createStreamBuffer(')
    expect(chatSrc).toContain('buf.end(')
  })
})

describe('chat store · replace 必须先丢缓冲', () => {
  it('⭐ replace 之前调用 activeBuffer.reset()', () => {
    const replaceBlock = chatSrc.slice(
      chatSrc.indexOf("case 'replace'"),
      chatSrc.indexOf("case 'sources'"),
    )
    // 顺序: reset 必须在 replaceMessageOf 之前
    // ⚠️ 8-V: 锚点同步更新 (落点从"当前选中会话"改成"这一轮所属的会话"), 意图不变。
    const resetAt = replaceBlock.indexOf('activeBuffer.reset()')
    const replaceAt = replaceBlock.indexOf('replaceMessageOf')
    expect(resetAt).toBeGreaterThanOrEqual(0)
    expect(replaceAt).toBeGreaterThanOrEqual(0)
    expect(resetAt).toBeLessThan(replaceAt)
  })

  it('⭐ error 之前也调用 reset (报错行前面不该冒出半截回答)', () => {
    const block = chatSrc.slice(chatSrc.indexOf("case 'error':"))
    const resetAt = block.indexOf('activeBuffer.reset()')
    // ⚠️ 锚点必须是**真正写气泡的那一行**(appendToMessageOf),
    //   不能用 '[错误]' —— 注释里也出现过这个字, 会匹配到注释行而误判顺序
    // ⭐⭐⭐ 8-V: 锚点从 appendToLastMessage 更新为 appendToMessageOf ——
    //   8-V 把"写气泡"的落点从"当前选中会话"改成了"**这一轮所属的会话**"
    //   (D1: 切会话不终止流 ⇒ A 的回答写进 B)。
    //   ⇒ 这里同步更新锚点, 但**守卫的意图一字未改**(仍是"reset 必须先于写气泡")。
    //   ⚠️ 顺带补一条肯定式断言: 写气泡**必须**用按会话 id 的那个写法 ——
    //     只钉"顺序"的守卫会在有人把落点改回 appendToLastMessage 时**仍然绿**
    //     (顺序对, 落点错) ⇒ 那就是一条守不住 D1 的守卫。
    const appendAt = block.indexOf('appendToMessageOf(')
    expect(resetAt).toBeGreaterThanOrEqual(0)
    expect(appendAt).toBeGreaterThanOrEqual(0)
    expect(resetAt).toBeLessThan(appendAt)
    // ⭐ 8-V: 写气泡**不许**再用"当前选中会话"那个写法 (D1 的病根)。
    expect(block).not.toContain('appendToLastMessage(')
  })

  it('interrupt 先冲刷缓冲再上屏追问 (否则追问会插在半截回答中间)', () => {
    const block = chatSrc.slice(
      chatSrc.indexOf("case 'interrupt'"),
      chatSrc.indexOf("case 'done'"),
    )
    const abortAt = block.indexOf('activeBuffer.abort')
    // ⚠️ 8-V: 锚点同步更新为 appendToMessageOf (落点按会话 id), 意图不变。
    const questionAt = block.indexOf('appendToMessageOf(writeTarget(), data.questio')
    expect(abortAt).toBeGreaterThanOrEqual(0)
    expect(abortAt).toBeLessThan(questionAt)
  })
})

describe('chat store · 收尾与停止', () => {
  it('⭐ stopGeneration 同时掐掉网络与缓冲', () => {
    const block = chatSrc.slice(chatSrc.indexOf('stopGeneration: ()'))
    expect(block).toContain('activeAbort?.abort()')
    expect(block).toContain('activeBuffer')
    expect(block).toContain('abort(')
  })

  it('⭐ 新一轮发送前清掉上一轮残留缓冲', () => {
    const block = chatSrc.slice(
      chatSrc.indexOf('sendMessage: async'),
      chatSrc.indexOf('activeBuffer = createStreamBuffer'),
    )
    expect(block).toContain('activeBuffer.reset()')
  })

  it('流正常结束时先 end 排空, 再置 isStreaming=false', () => {
    const tail = chatSrc.slice(chatSrc.indexOf('// 流正常读完'))
    const endAt = tail.indexOf('buf.end(')
    const setAt = tail.indexOf('set({ isStreaming: false })')
    expect(endAt).toBeGreaterThanOrEqual(0)
    expect(setAt).toBeGreaterThan(endAt)
  })

  it('出错时先处理缓冲再写 [错误] 行 (顺序反了正文会拼错)', () => {
    const catchBlock = chatSrc.slice(
      chatSrc.indexOf('} catch (e: any) {'),
      chatSrc.indexOf('// 流正常读完'),
    )
    const bufAt = catchBlock.indexOf('const buf = activeBuffer')
    // 同样不能用 '[错误]' 作锚点 —— 注释里也有, 会匹配到注释行
    // ⚠️ 8-V: 锚点同步更新为 appendToMessageOf (落点按会话 id), 意图不变。
    const appendErrAt = catchBlock.indexOf('appendToMessageOf(convId,')
    expect(bufAt).toBeGreaterThanOrEqual(0)
    expect(appendErrAt).toBeGreaterThanOrEqual(0)
    expect(bufAt).toBeLessThan(appendErrAt)
  })

  it('两条退出路径都把 activeAbort 置空 (否则下次 stop 会打到旧 controller)', () => {
    const body = chatSrc.slice(chatSrc.indexOf('} catch (e: any) {'))
    const occurrences = body.split('activeAbort = null').length - 1
    expect(occurrences).toBeGreaterThanOrEqual(2)
  })
})
