/**
 * ============================================================
 * 对话流: 员工 / 动作 / 审批 新事件 (前端重构 P3)
 * ============================================================
 *
 * ⭐ 这些事件存在的理由是一个具体的产品缺陷: 在此之前, 对话流里
 *   **完全认不出是哪个员工在干活**, 也看不见他调了什么工具。
 *   step 事件只带节点名 `hr_assistant_employee`, 前端把它当标签显示;
 *   task_id 从不出现在任何事件里, 用户在对话里派了单、切到任务台
 *   却找不到对应任务。
 *
 * ⚠️ 这里测的是 **chatSseReducer**(纯函数), 不是 chat store 本身:
 *   store 顶部 import 了 @ant-design/x 的 XStream, 在 jsdom 下加载整条
 *   antd 模块链会撞上它内部的 directory import 而直接报错 —— 事件映射
 *   逻辑因此**完全无法被测试覆盖**。抽成纯 reducer 正是为了让这块逻辑
 *   可测(见 chatSseReducer.ts 顶部说明)。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { reduceSseState, TRANSIENT_RESET, type SseSlice } from '../src/stores/chatSseReducer'

/** 一个"空但合法"的初始状态
 *
 * ⚠️ 这个 helper 必须**镜像真实的 SseSlice** —— 它漏字段时不会有任何
 *   报错(vitest 不做类型检查), 只是让"TRANSIENT_RESET 覆盖全部瞬时态"
 *   那条守卫失真: stopNotice 就曾在这里漏了好一阵(断言的精确列表是
 *   按 TRANSIENT_RESET 自己列的, 少一个字段两边一起少, 谁也发现不了)。
 *   下面那条"每个键都必须是 SseSlice 的真实字段"就是为此而设。
 */
function initial(): SseSlice {
  return {
    thinkingSteps: [],
    thinkingNow: null,
    currentRole: { name: '小助手', badge: '助' },
    sources: [],
    sourcesHidden: 0,
    runId: null,
    transfer: null,
    activeEmployee: null,
    actions: [],
    currentTool: null,
    approvalRequest: null,
    taskId: null,
    error: null,
    stopNotice: false,
  }
}

/** 依次把若干事件打进状态, 返回最终状态 */
function play(events: any[], start?: SseSlice): SseSlice {
  let s = start ?? initial()
  for (const e of events) {
    const patch = reduceSseState(s, e)
    if (patch) s = { ...s, ...patch }
  }
  return s
}

beforeEach(() => {
  /* TRANSIENT_RESET 本身在下面被断言, 无需每例重建 */
})

describe('employee 事件（受理人条）', () => {
  // ⭐ 切片 4 · 4-9：这条事件**恢复**了 —— 切片 1 之前后端就在下发
  //   （`master:backend/app/api/chat.py:1206`），切片 1 换内核时没被补回来
  //   ⇒ 前端受理人条成了死 UI。4-9 让后端在内核换身份时重新下发。
  it('落成 activeEmployee', () => {
    const s = play([
      {
        type: 'employee',
        employee_id: 'hr_assistant',
        display_name: 'HR 助理',
        title: '人事行政专员',
        avatar: 'hr_assistant',
      },
    ])
    expect(s.activeEmployee).toEqual({
      employeeId: 'hr_assistant',
      displayName: 'HR 助理',
      title: '人事行政专员',
      avatar: 'hr_assistant',
      status: undefined,
    })
  })

  it('avatar 缺失时回落到 employee_id(保证头像一定有图可映射)', () => {
    const s = play([{ type: 'employee', employee_id: 'ops' }])
    expect(s.activeEmployee?.avatar).toBe('ops')
  })

  it('⭐ 空 employee_id = 回到主管 ⇒ 受理人条清掉', () => {
    // 后端 `handoff_to: chief` ⇒ 身份切回空串 ⇒ 前端不许留着一个已经不受理的人
    const s = play([{ type: 'employee', employee_id: 'ops' }, { type: 'employee', employee_id: '' }])
    expect(s.activeEmployee).toBeNull()
  })
})

describe('task 事件 · task_id 回传', () => {
  it('落成 taskId', () => {
    const s = play([{ type: 'task', task_id: 'task_abc123' }])
    expect(s.taskId).toBe('task_abc123')
  })

  it('⭐ action 事件带 task_id 时也落(不必非得是 task 事件)', () => {
    // 后端所有事件都统一回传 task_id, 前端不该只认一种事件
    const s = play([{ type: 'action', task_id: 'task_from_action', risk_level: 'WRITE' }])
    expect(s.taskId).toBe('task_from_action')
  })
})

describe('tool_call vs action', () => {
  it('tool_call 只更新"正在调用"指示器, 不进流水', () => {
    const s = play([{ type: 'tool_call', tool_name: 'hr_search', server_id: 'hr_server' }])
    expect(s.currentTool).toBe('hr_search')
    expect(s.actions).toHaveLength(0)
  })

  it('action 进流水并清掉指示器', () => {
    const s = play([
      { type: 'tool_call', tool_name: 'hr_search' },
      {
        type: 'action',
        action_id: 7,
        tool_name: 'hr_create_ticket',
        server_id: 'hr_server',
        risk_level: 'WRITE',
        status: 'EXECUTED',
        args_preview: '{"title":"入职"}',
        idempotency_key: 'k1',
      },
    ])
    expect(s.currentTool).toBeNull()
    expect(s.actions).toHaveLength(1)
    expect(s.actions[0]).toMatchObject({
      actionId: 7,
      toolName: 'hr_create_ticket',
      riskLevel: 'WRITE',
      argsPreview: '{"title":"入职"}',
    })
  })

  it('多个动作按发生顺序追加', () => {
    const s = play([
      { type: 'action', tool_name: 'a', risk_level: 'WRITE' },
      { type: 'action', tool_name: 'b', risk_level: 'WRITE' },
    ])
    expect(s.actions.map((a) => a.toolName)).toEqual(['a', 'b'])
  })
})

describe('approval_required 事件', () => {
  it('落成 approvalRequest 并清掉指示器', () => {
    const s = play([
      { type: 'tool_call', tool_name: 'finance_pay' },
      {
        type: 'approval_required',
        action_id: 9,
        tool_name: 'finance_pay',
        risk_level: 'EXTERNAL',
        requested_by: 'tester',
      },
    ])
    expect(s.currentTool).toBeNull()
    expect(s.approvalRequest).toMatchObject({
      actionId: 9,
      toolName: 'finance_pay',
      riskLevel: 'EXTERNAL',
      requestedBy: 'tester',
    })
  })
})

describe('瞬时态清理', () => {
  it('thinking_start 清空全部瞬时态', () => {
    // ⚠️ 漏清任何一项的后果: 第二轮顶着上一轮的"等审批"横幅与动作流水,
    //   而那一轮其实早就结束了。
    // ⚠️ 2026-12-08（4-8）: 原来这里用 `employee` 事件把状态弄脏 ——
    //   那个事件已退役（后端从不下发）⇒ 改用 `action` 事件（后端真的会发）。
    const dirty = play([
      { type: 'action', tool_name: 'a', risk_level: 'WRITE' },
      { type: 'approval_required', tool_name: 'a' },
      { type: 'task', task_id: 'task_x' },
      { type: 'tool_call', tool_name: 'b' },
    ])
    // 先确认确实是"脏"的, 否则下面的断言是空跑
    expect(dirty.approvalRequest).not.toBeNull()
    expect(dirty.taskId).not.toBeNull()

    const after = play([{ type: 'thinking_start' }], dirty)
    expect(after.activeEmployee).toBeNull()
    expect(after.actions).toEqual([])
    expect(after.approvalRequest).toBeNull()
    expect(after.taskId).toBeNull()
    expect(after.currentTool).toBeNull()
  })

  it('TRANSIENT_RESET 覆盖了全部 13 个瞬时态字段(漏一个就漏一次清理)', () => {
    expect(Object.keys(TRANSIENT_RESET).sort()).toEqual(
      [
        'actions',
        'activeEmployee',
        'approvalRequest',
        'currentTool',
        'error',
        'sources',
        // sourcesHidden: 被截断未展示的来源条数 (2026-10-22, A-4)
        //   漏清 → 上一轮说"还有 3 条未展示", 下一轮面板还挂着它
        'sourcesHidden',
        // runId: 本轮 trace 的 run id (2026-10-22, B-6)
        //   漏清 → 「查看本次 trace」入口指向**上一轮**的运行
        'runId',
        // stopNotice: 用户停止生成的横幅驱动字段 (SPEC Phase 3-4)
        'stopNotice',
        'taskId',
        'thinkingNow',
        'thinkingSteps',
        'transfer',
      ].sort()
    )
  })

  it('⭐ TRANSIENT_RESET 的每个键都必须是 SseSlice 的真实字段(防拼错键名)', () => {
    // 精确列表断言只能盯住 TRANSIENT_RESET 自身的增删;
    // 拼错一个键名(比如 sourcesHiden)它照样绿, 而那个字段永远不会被清。
    const sliceKeys = Object.keys(initial())
    const bad = Object.keys(TRANSIENT_RESET).filter((k) => !sliceKeys.includes(k))
    expect(bad).toEqual([])
  })
})

describe('既有行为不变 + 向后兼容', () => {
  it('role 事件已退役: 收到也不许改状态（currentRole 保持默认）', () => {
    // ⚠️ 2026-12-08（4-8）: 原来这里断言「role 仍能落, 且 color 必须透传」。
    //   后端 SSE 事件类型全集里**没有** `role` ⇒ 那条断言固化的是
    //   **永远不会发生的契约** ⇒ 改为退役口径。
    const before = initial().currentRole
    const s = play([{ type: 'role', role: '知识管家', badge: '知', color: '#4C82D6' }])
    expect(s.currentRole).toEqual(before)
  })

  it('sources 仍做 doc_id → docId 映射', () => {
    // 漏映射的后果: 来源都渲染出来了但点了跳不过去, 且不报错
    const s = play([
      { type: 'sources', sources: [{ title: 'T', source: 'doc', score: 0.9, doc_id: 'd1' }] },
    ])
    expect(s.sources[0].docId).toBe('d1')
  })

  it('reasoning → step 的接力: 同一 step 的指示被清掉', () => {
    const s = play([
      { type: 'reasoning', step: 'supervisor', label: '智能调度', desc: '' },
      { type: 'step', step: 'supervisor', label: '智能调度', desc: '' },
    ])
    expect(s.thinkingNow).toBeNull()
    expect(s.thinkingSteps).toHaveLength(1)
  })

  it('不认识的 event type 返回 null 而不是抛(后端加新事件不该让流挂掉)', () => {
    expect(reduceSseState(initial(), { type: 'some_future_event', foo: 1 })).toBeNull()
  })

  it('需要副作用的事件(token/replace/error/interrupt)归 chat.ts, 这里返回 null', () => {
    for (const t of ['token', 'replace', 'interrupt', 'error', 'thinking_end', 'done', 'safety']) {
      expect(reduceSseState(initial(), { type: t })).toBeNull()
    }
  })
})
