/**
 * ============================================================
 * chatAgentEvents.test.ts — 多智能体委派轨迹的 SSE 事件映射 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. `agent` start → 追加一条执行中轨迹; 带 task_id 时同步挂起任务 id;
 *   2. `agent` result → 合并到最近一条同 agentId 的未完成 start (不新增行),
 *      保留 task, 写入 ok / ms / summary / error;
 *   3. 没有对应 start 的孤立 result → 补一条 (不丢事件);
 *   4. 新一轮 (thinking_start) → agents 随 TRANSIENT_RESET 清零;
 *   5. 不认识的事件 → 返回 null (不改状态)。
 */

import { describe, it, expect } from 'vitest'
import { reduceSseState, TRANSIENT_RESET, type SseSlice } from '../src/stores/chatSseReducer'

function base(): SseSlice {
  return { ...TRANSIENT_RESET, currentRole: null } as unknown as SseSlice
}

describe('agent 事件 → 委派轨迹', () => {
  it('start 追加执行中轨迹, 带 task_id 时同步 taskId', () => {
    const patch = reduceSseState(base(), {
      type: 'agent',
      phase: 'start',
      agent_id: 'diagnostician',
      parent_agent: 'ops_lead',
      task: '诊断 1 号循环水泵振动',
      task_id: 'task-9',
    })
    expect(patch?.agents).toEqual([
      {
        agentId: 'diagnostician',
        parentAgent: 'ops_lead',
        phase: 'start',
        task: '诊断 1 号循环水泵振动',
      },
    ])
    expect(patch?.taskId).toBe('task-9')
  })

  it('result 合并到最近一条同 agent 的 start (不新增行, 保留 task)', () => {
    const started = { ...base(), agents: reduceSseState(base(), {
      type: 'agent', phase: 'start', agent_id: 'diagnostician', parent_agent: 'ops_lead', task: '诊断',
    })!.agents! }
    const patch = reduceSseState(started, {
      type: 'agent',
      phase: 'result',
      agent_id: 'diagnostician',
      parent_agent: 'ops_lead',
      ok: true,
      ms: 120,
      summary: '轴承磨损',
    })
    const agents = patch!.agents!
    expect(agents).toHaveLength(1)
    expect(agents[0]).toMatchObject({
      agentId: 'diagnostician',
      parentAgent: 'ops_lead',
      phase: 'result',
      task: '诊断',
      ok: true,
      ms: 120,
      summary: '轴承磨损',
    })
  })

  it('两次同名委派: result 只合并最近一条 start', () => {
    let st: SseSlice = base()
    st = { ...st, agents: reduceSseState(st, { type: 'agent', phase: 'start', agent_id: 'x', parent_agent: 'ops_lead', task: 'A' })!.agents! }
    st = { ...st, agents: reduceSseState(st, { type: 'agent', phase: 'start', agent_id: 'x', parent_agent: 'ops_lead', task: 'B' })!.agents! }
    st = { ...st, agents: reduceSseState(st, { type: 'agent', phase: 'result', agent_id: 'x', parent_agent: 'ops_lead', ok: true, ms: 5 })!.agents! }
    expect(st.agents).toHaveLength(2)
    expect(st.agents[0].phase).toBe('start')
    expect(st.agents[1]).toMatchObject({ phase: 'result', task: 'B', ok: true })
  })

  it('孤立 result (没有对应 start) → 补一条, 失败态带 error', () => {
    const patch = reduceSseState(base(), {
      type: 'agent',
      phase: 'result',
      agent_id: 'verifier',
      parent_agent: 'ops_lead',
      ok: false,
      ms: 30,
      error: '预算耗尽',
    })
    expect(patch?.agents).toEqual([
      {
        agentId: 'verifier',
        parentAgent: 'ops_lead',
        phase: 'result',
        task: undefined,
        ok: false,
        ms: 30,
        summary: undefined,
        error: '预算耗尽',
      },
    ])
  })

  it('新一轮 (thinking_start) 清空 agents (TRANSIENT_RESET)', () => {
    const st: SseSlice = {
      ...base(),
      agents: [{ agentId: 'a', parentAgent: 'ops_lead', phase: 'start' }],
    }
    const patch = reduceSseState(st, { type: 'thinking_start' })
    expect(patch?.agents).toEqual([])
  })

  it('不认识的事件返回 null (不改状态)', () => {
    expect(reduceSseState(base(), { type: 'employee' })).toBeNull()
  })
})
