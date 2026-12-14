/**
 * ============================================================
 * workflowMode.test.ts — 自定义工作流模式（前端）
 * ============================================================
 *
 * 守的性质:
 *   1. ⭐ 「计划读不出来」与「没有步骤」必须**可区分** ——
 *      坏 JSON 渲染成"没有步骤"就是把故障说成了事实。
 *   2. ⭐ 工作流列表**取不到**时，store 要**记错误**（而不是给一个空列表）
 *      ⇒ 界面走 fetchPhase ⇒ 说「取不到」。
 *   3. ⭐ 建任务时选了工作流 ⇒ 请求**必须带** workflow_id
 *      （不带 = 后端走自动计划 = 用户写的步骤被丢掉）。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
// ⚠️ 本文件是 **.ts**（不是 .tsx）⇒ 组件渲染用 createElement（JSX 在 .ts 里不合法）。
import { createElement } from 'react'
import { render, screen } from '@testing-library/react'
import { parsePlanSteps } from '../src/planSteps'
import PlanStepsCard from '../src/components/PlanStepsCard'
import { useWorkflowsStore } from '../src/stores/workflows'
import { useWorkforceStore } from '../src/stores/workforce'
import * as workflowsApi from '../src/api/workflows'
import * as tasksApi from '../src/api/tasks'
import type { TaskItem } from '../src/api/tasks'
import type { WorkflowItem } from '../src/api/workflows'

const WORKFLOW: WorkflowItem = {
  workflow_id: 'wf_test',
  name: '排障流程',
  description: '',
  steps: [{ index: 1, title: '查现状', acceptance: '写清楚了', instructions: '先看工单' }],
  default_employee_id: 'it_support',
  version: 1,
  active: true,
}

function fakeTask(): TaskItem {
  return {
    task_id: 'task_1',
    title: 't',
    goal: 'g',
    acceptance_criteria: '',
    employee_id: 'it_support',
    source: 'manual',
    created_by: 'u1',
    parent_task_id: null,
    status: 'PENDING',
    plan_json: '{}',
    result_json: '{}',
    conversation_id: null,
    created_at: '',
    updated_at: '',
    finished_at: null,
  } as unknown as TaskItem
}

describe('计划步骤解析', () => {
  it('坏 JSON 必须报「读不出来」，不能当成「没有步骤」', () => {
    const parsed = parsePlanSteps('{not json')
    expect(parsed.ok).toBe(false)
    if (!parsed.ok) expect(parsed.reason).toContain('读不出来')
  })

  it('空计划是「没有步骤」，不是故障', () => {
    const parsed = parsePlanSteps('{}')
    expect(parsed.ok).toBe(true)
    if (parsed.ok) expect(parsed.steps).toEqual([])
  })

  it('正常计划带出步骤、验收标准与执行说明', () => {
    const parsed = parsePlanSteps(
      JSON.stringify({
        steps: [
          { index: 1, title: '查现状', acceptance: '写清楚了', instructions: '先看工单', status: 'passed' },
        ],
      }),
    )
    expect(parsed.ok).toBe(true)
    if (parsed.ok) {
      expect(parsed.steps).toHaveLength(1)
      expect(parsed.steps[0].instructions).toBe('先看工单')
      expect(parsed.steps[0].status).toBe('passed')
    }
  })

  it('steps 不是列表 ⇒ 报「读不出来」（不静默当空）', () => {
    const parsed = parsePlanSteps(JSON.stringify({ steps: 'oops' }))
    expect(parsed.ok).toBe(false)
  })
})

describe('工作流 store', () => {
  beforeEach(() => {
    useWorkflowsStore.setState({ workflows: [], loading: false, error: null, saving: false })
  })

  it('取到 ⇒ 列表落库、错误清空', async () => {
    const spy = vi.spyOn(workflowsApi, 'listWorkflows').mockResolvedValue({
      workflows: [WORKFLOW],
      total: 1,
    })
    await useWorkflowsStore.getState().load()
    expect(useWorkflowsStore.getState().workflows).toHaveLength(1)
    expect(useWorkflowsStore.getState().error).toBeNull()
    spy.mockRestore()
  })

  it('⭐ 取不到 ⇒ 记错误（界面据此说「取不到」，不是「没有」）', async () => {
    const spy = vi.spyOn(workflowsApi, 'listWorkflows').mockRejectedValue(new Error('接口挂了'))
    await useWorkflowsStore.getState().load()
    expect(useWorkflowsStore.getState().error).toBeTruthy()
    expect(useWorkflowsStore.getState().workflows).toEqual([])
    spy.mockRestore()
  })
})

describe('建任务带工作流', () => {
  it('⭐ 选了工作流 ⇒ 请求必须带 workflow_id（不带就退回自动计划）', async () => {
    const createSpy = vi.spyOn(tasksApi, 'createTask').mockResolvedValue(fakeTask())
    const listSpy = vi.spyOn(tasksApi, 'listTasks').mockResolvedValue({
      tasks: [],
      total: 0,
      active_total: 0,
    })
    await useWorkforceStore.getState().createTask({
      title: '按流程干活',
      employee_id: 'it_support',
      workflow_id: 'wf_test',
    })
    expect(createSpy).toHaveBeenCalled()
    const payload = createSpy.mock.calls[0][0] as { workflow_id?: string }
    expect(payload.workflow_id).toBe('wf_test')
    createSpy.mockRestore()
    listSpy.mockRestore()
  })
})

/**
 * ============================================================
 * 「计划步骤」卡（共享组件）—— 任务台与员工工作台**同一份**
 * ============================================================
 *
 * ⭐ 守的性质:
 *   1. ⭐ **坏字段 ⇒ 说「计划读不出来」**, 不说「没有步骤」
 *      （把故障说成事实 = 这一族的病根）。
 *   2. ⭐ **列名不许与同屏别处重名**:
 *      「状态」是**任务**的状态（任务台列表 / 员工工作台任务表各有一列）⇒
 *      步骤那一列必须叫「执行情况」；动作账本有一列叫「结果」⇒
 *      步骤的小结必须叫「小结」。
 *      ⇒ 断言**按字面量**钉住列名 —— 改列名会当场红（这正是要的）。
 *   3. ⭐ 步骤内容（标题 / 验收标准 / 执行说明）要**真的画出来**
 *      —— 员工执行时靠它知道这一步要做什么。
 */
describe('「计划步骤」卡（共享组件）', () => {
  const PLAN = JSON.stringify({
    steps: [
      {
        index: 1,
        title: '查现状',
        acceptance: '写清楚了现状',
        instructions: '先看工单再动手',
        status: 'passed',
        summary: '工单已读',
      },
    ],
  })

  it('⭐⭐ 坏字段 ⇒ 显示「计划读不出来」，不是「没有步骤」', () => {
    render(createElement(PlanStepsCard, { planJson: '{not json' }))
    expect(screen.getByText('计划读不出来')).toBeTruthy()
    expect(screen.queryByText(/还没有计划步骤/)).toBeNull()
  })

  it('⭐⭐ 空计划 ⇒ 「还没有计划步骤」（真的没有，不是故障）', () => {
    render(createElement(PlanStepsCard, { planJson: '{}' }))
    expect(screen.getByText(/还没有计划步骤/)).toBeTruthy()
    expect(screen.queryByText('计划读不出来')).toBeNull()
  })

  it('⭐⭐⭐ 列名必须是「执行情况」/「小结」（不许与同屏的「状态」「结果」重名）', () => {
    render(createElement(PlanStepsCard, { planJson: PLAN }))
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers).toEqual(['#', '步骤', '验收标准', '执行说明', '执行情况', '小结'])
    // ⭐ 断言「不含」而不是「不含某几个」: 将来多出一列也叫「状态」照样红
    expect(headers.some((h) => (h ?? '').includes('状态'))).toBe(false)
  })

  it('⭐⭐ 步骤内容真的画出来（标题 / 验收标准 / 执行说明 / 状态 / 小结）', () => {
    render(createElement(PlanStepsCard, { planJson: PLAN }))
    expect(screen.getByText('查现状')).toBeTruthy()
    expect(screen.getByText('写清楚了现状')).toBeTruthy()
    expect(screen.getByText('先看工单再动手')).toBeTruthy()
    expect(screen.getByText('通过')).toBeTruthy()
    expect(screen.getByText('工单已读')).toBeTruthy()
  })
})
