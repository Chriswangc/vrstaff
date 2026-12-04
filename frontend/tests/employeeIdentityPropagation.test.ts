/**
 * ============================================================
 * 员工身份: employee_id 必须发到后端 (2026-10-03)
 * ============================================================
 *
 * ⭐ 这条链路曾经**完全不存在**, 症状是用户报告的:
 *   在员工名册点开「财务专员」问"你能干什么", 收到
 *   "我是企业内部知识库助手, 主要帮你处理: 1. 查系统文档 2. 故障排查…",
 *   而名册卡上写着「报销/发票/结算/预算口径」。
 *
 *   链路是 EmployeeWorkspace → ChatWindow(employeeId) → sendMessage(opts)
 *     → fetchStream body.employee_id → 后端 ChatRequest.employee_id
 *     → create_initial_state → route_after_intent 走 employee_dispatch。
 *
 *   任何一环漏掉, 员工身份都在这一环上**静默**消失: 不报错, 只是
 *   悄悄退回通用助手。所以这里对**每一环**都断言, 而不是只测端到端 ——
 *   端到端绿而中间某环断了, 下次重构照样复现。
 *
 * 另外守住"不发"这一侧: 通用对话**不能**带 employee_id。后端靠
 * "字段缺失"把受理人清空(见 create_initial_state 的恒等赋值),
 * 要是这里发一个空串或 undefined 过去, 身份会从 checkpoint 残留,
 * 通用对话被上一位的员工接管。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

// ⚠️ chat store 顶层 import 了 @ant-design/x(XStream), 其内部 antd 的
//   directory import 绕过 vitest 的 alias(见 chatStoreStreaming.test.ts)。
vi.mock('@ant-design/x', () => ({
  // 空的异步迭代器: 让 for-await 立刻结束, 本文件只关心**请求体**。
  XStream: () => ({ async *[Symbol.asyncIterator]() {} }),
}))

/** 捕获 sendMessage 实际发出的请求体 */
const sentBodies: any[] = []

vi.mock('../src/api/client', () => ({
  fetchStream: vi.fn(async (_url: string, body: unknown) => {
    sentBodies.push(body)
    return { ok: true, body: null } as unknown as Response
  }),
  getAccessToken: () => 'test-token',
}))

const { useChatStore } = await import('../src/stores/chat')
const { useConversationStore } = await import('../src/stores/conversation')

const chatSrc = readFileSync(resolve(__dirname, '../src/stores/chat.ts'), 'utf-8')
const chatWindowSrc = readFileSync(resolve(__dirname, '../src/components/ChatWindow.tsx'), 'utf-8')
const workspaceSrc = readFileSync(resolve(__dirname, '../src/components/EmployeeWorkspace.tsx'), 'utf-8')

beforeEach(() => {
  sentBodies.length = 0
  useConversationStore.setState({ conversations: [], activeConversationId: null })
  useChatStore.setState({ isStreaming: false, error: null })
})

// ============================================================
// 一、store: employee_id 进请求体
// ============================================================

describe('chat store: employee_id 进入请求体', () => {
  it('带 employeeId 时请求体含 employee_id', async () => {
    await useChatStore.getState().sendMessage('你能干什么', { employeeId: 'finance' })
    expect(sentBodies).toHaveLength(1)
    expect(sentBodies[0].employee_id).toBe('finance')
  })

  it('不带 opts 时**不出现** employee_id 键', async () => {
    // ⚠️ 断言的是"键不存在"而不是"值为空": 后端用字段缺失来清空受理人,
    // 发一个 employee_id: "" 过去语义完全不同。
    await useChatStore.getState().sendMessage('VPN 连不上怎么办')
    expect(sentBodies).toHaveLength(1)
    expect('employee_id' in sentBodies[0]).toBe(false)
  })

  it('空字符串 employeeId 也不发(防御调用方传了空值)', async () => {
    await useChatStore.getState().sendMessage('你好', { employeeId: '' })
    expect('employee_id' in sentBodies[0]).toBe(false)
  })

  it('employee_id 与 task_id 正交: 带员工但无任务也照发', async () => {
    // 两者是"这是谁"与"这是不是任务"两个独立判据, 不能互相取代。
    await useChatStore.getState().sendMessage('报销标准是什么', { employeeId: 'finance' })
    expect(sentBodies[0].employee_id).toBe('finance')
    expect('task_id' in sentBodies[0]).toBe(false)
  })
})

// ============================================================
// 二、组件: 每一环都接上了 (静态断言)
// ============================================================

describe('组件链路: employeeId 一路传到底', () => {
  it('EmployeeWorkspace 把 employee_id 传给 ChatWindow', () => {
    expect(workspaceSrc).toMatch(/<ChatWindow\s+employeeId=\{employee\.employee_id\}/)
  })

  it('ChatWindow 声明了 employeeId prop', () => {
    // 2026-10-26: props 多了 autoSendPending(主管首页的带问跳转在此落地),
    // employeeId 的语义一字未变; 正则跟着新形态走。
    expect(chatWindowSrc).toMatch(/function ChatWindow\(\{\s*employeeId,\s*\n?\s*autoSendPending = false/)
    expect(chatWindowSrc).toMatch(/employeeId\?:\s*string/)
  })

  it('⭐ ChatWindow 的**每一个** sendMessage 调用都带 employeeId', () => {
    // 曾经的漏洞形态: 主发送路径传了, "重新生成"和"编辑重发"两条
    // 辅助路径忘传 —— 用户重发一次就掉回通用助手, 且只在重发时复现,
    // 极难对上。逐个调用点断言, 而不是只断言"至少有一处传了"。
    //
    // ⚠️ 两个坑:
    //   1. 不能用 `sendMessage\([^)]*\)` —— 参数里嵌套着 `value.trim()`,
    //      会在第一个 `)` 处截断, 三个调用点只数得出一个(实测踩过)。
    //      改成分段扫描, 每段看后面若干字符。
    //   2. 必须**先剥注释**: 文档里写着 "sendMessage(…)" 的说明文字会被
    //      当成调用点, 让断言以"漏传"的形式变红 —— 守卫自己把自己弄红。
    const code = chatWindowSrc
      .replace(/\/\*[\s\S]*?\*\//g, '')  // 块注释
      .replace(/^\s*\/\/.*$/gm, '')     // 行注释
    const calls = code.split('sendMessage(').slice(1)
    expect(calls.length).toBeGreaterThanOrEqual(3)
    const missing = calls.filter((tail) => !tail.slice(0, 120).includes('employeeId'))
    expect(missing, '这些 sendMessage 调用没有透传 employeeId: ' + missing.length).toHaveLength(0)
  })

  it('通用对话入口不传 employeeId(保持老路径不变)', () => {
    // ChatRetrievalPage 里的 <ChatWindow /> 不带 employeeId —— 这是"通用问答(主管)"与
    // "员工工作台"的唯一分叉点。
    // 2026-10-26: chat 视图的组装从 App.tsx 移入 ChatRetrievalPage (三栏新架构),
    // 仍带 autoSendPending(主管首页带问跳转的落地点), 但**仍然不传
    // employeeId** —— 主管对话的身份分叉语义一字未变。
    const pageSrc = readFileSync(resolve(__dirname, '../src/components/pages/ChatRetrievalPage.tsx'), 'utf-8')
    expect(pageSrc).toMatch(/<ChatWindow\s+autoSendPending\s*\/>/)
    expect(pageSrc).not.toMatch(/<ChatWindow\s+employeeId/)
  })

  it('store 的请求体用条件展开, 不发 employee_id: undefined', () => {
    // `{...cond ? {k:v} : {}}` 而不是 `{employee_id: opts?.employeeId}` ——
    // 后者会发一个 undefined 字段, JSON.stringify 之后**键仍然存在**,
    // Pydantic 收到的是 employee_id=None, "键缺失"与"值为 None"在这里
    // 不等价。
    expect(chatSrc).toMatch(/opts\?\.employeeId\s*\?\s*\{\s*employee_id:\s*opts\.employeeId\s*\}\s*:\s*\{\}/)
  })
})
