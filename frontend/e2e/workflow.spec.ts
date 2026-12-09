/**
 * ============================================================
 * workflow.spec.ts — 自定义工作流模式（浏览器级）
 * ============================================================
 *
 * ⭐ 这条用例守的是**整条链路的最后一环**:
 *   用户自己编一套步骤 → 建任务时选中它 → 任务按这套步骤跑 →
 *   任务详情里看得见步骤清单与进度。
 *
 * ⭐⭐ 断言落在**两个独立来源**上（项目纪律）:
 *   · 后端真相 = `GET /api/tasks/{id}` 的 `workflow_id` 与 `plan_json`；
 *   · 界面真相 = 任务详情里的「计划步骤」卡。
 *   只断言界面 = 断言自己；只断言接口 = 没验到界面。
 *
 * ⭐ 为什么「计划步骤的标题就是用户写的那句」能证明**没走初始化器**:
 *   自动计划里，步骤来自 LLM（假 LLM 的固定剧本）⇒ 标题必然是「第 1 步」；
 *   工作流模式下，步骤来自**用户写的快照** ⇒ 标题是用户那句。
 *   ⇒ 断言标题相等 = 证明计划**不是**模型现编的（= 初始化器被跳过了）。
 *
 * ⭐⭐⭐ 第二条用例守的是**员工侧**（2026-12-09 补）:
 *   「步骤清单」是**执行者**要用的东西 —— 员工工作台的任务详情里
 *   也必须画同一张卡（共享组件 ⇒ 两处界面同一套列名）。
 *   ⇒ 断言落在**员工工作台**里那张卡上，而不是「任务台那张 ⇒ 员工侧也算有」。
 *
 * ⚠️ 不许 skip（e2eSkipDiscipline 守卫）：本用例不依赖向量路 / 模型目录，
 *   在任何隔离环境里都成立。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView, gotoEmployeeWorkspace } from './nav'
import { apiGet, apiPost } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 600_000 })

interface TaskTruth {
  task_id: string
  title: string
  status: string
  employee_id: string
  workflow_id?: string
  workflow_version?: number
  plan_json: string
}

/**
 * ⭐ 造一个「工作流 + 用它建的任务」（走**真实 UI**）。
 *
 * 为什么要抽成 helper: 两条用例要**同一条链路的两个界面**
 * （任务台 / 员工工作台）⇒ 前半段（建工作流 → 建任务 → 跑它）必须一样
 * ⇒ 抽一处 ⇒ 两条用例只差「去哪个界面看」。
 */
async function createWorkflowTask(
  page: Page,
  request: APIRequestContext,
  stamp: number,
): Promise<{ taskId: string; employeeId: string; stepTitle: string; taskTitle: string }> {
  const wfName = `E2E 工作流 ${stamp}`
  const stepTitle = `E2E 第一步 ${stamp}`
  const taskTitle = `E2E 工作流任务 ${stamp}`

  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoView(page, 'orchestration')

  // ---------- 1. 打开「工作流」页签 ----------
  await page.getByText('工作流', { exact: true }).waitFor({ state: 'visible', timeout: 30_000 })
  await page.getByText('工作流', { exact: true }).click()

  // ---------- 2. 新建一个两项工作流（走真实 UI） ----------
  await page.getByRole('button', { name: '新建工作流' }).click()
  await page.getByPlaceholder('例如: 工单排障流程').fill(wfName)
  await page.getByPlaceholder('这一步做什么（标题）').first().fill(stepTitle)
  await page
    .getByPlaceholder('这一步怎样算做完（验收标准，必填）')
    .first()
    .fill('第一步的验收标准写清楚了')
  await page.getByPlaceholder('执行说明（可选）：这一步具体怎么做').first().fill('先看工单再动手')
  // ⚠️ antd 会给**两个汉字**的按钮标签插一个空格 ⇒ 一律用正则（/创\s*建/）
  await page.getByRole('button', { name: /创\s*建/ }).click()

  await expect(
    page.getByRole('row').filter({ hasText: wfName }),
    '新建的工作流没出现在列表里',
  ).toBeVisible({ timeout: 30_000 })

  // ---------- 3. 用它建一个任务并指派员工（走真实 UI） ----------
  await page.getByText('任务台', { exact: true }).waitFor({ state: 'visible', timeout: 30_000 })
  await page.getByText('任务台', { exact: true }).click()

  await page.getByRole('button', { name: '新建任务' }).click()
  await page.getByPlaceholder('例如: 提交 8 月差旅报销').fill(taskTitle)
  await page.getByPlaceholder('做完什么算完成').fill('把这一步做完')

  // 派给哪个员工 —— 取下拉里的第一项（名册由包派生，名字会变）
  const employeeSelect = page
    .locator('.ant-form-item', { hasText: '派给哪个员工' })
    .locator('.ant-select-selector')
  await employeeSelect.click()
  await page.locator('.ant-select-item-option').first().click()

  // ⭐ 选中刚建的工作流 —— 这一步是「工作流模式」的入口
  const workflowSelect = page
    .locator('.ant-form-item', { hasText: '工作流（可选）' })
    .locator('.ant-select-selector')
  await workflowSelect.click()
  await page.locator('.ant-select-item-option').filter({ hasText: wfName }).first().click()

  await page.getByRole('button', { name: /确\s*定/ }).click()

  const row = page.getByRole('row').filter({ hasText: taskTitle })
  await expect(row, '任务台里找不到刚建的任务').toBeVisible({ timeout: 30_000 })

  // ---------- 4. 后端真相：任务用的是工作流，且计划就是用户写的那一步 ----------
  const list = await apiGet<{ tasks: TaskTruth[] }>(request, '/api/tasks?limit=50')
  const truth = list.tasks.find((t) => t.title === taskTitle)
  expect(truth, '后端任务列表里找不到刚建的任务').toBeTruthy()
  const taskId = truth!.task_id

  // ---------- 5. 跑它（API 驱动执行: 这一步会同步跑完整个 harness） ----------
  await apiPost(request, `/api/tasks/${taskId}/run`, undefined, { timeout: 300_000 })

  const after = await apiGet<TaskTruth>(request, `/api/tasks/${taskId}`)
  expect(after.workflow_id, '任务没绑上工作流 ⇒ 不是工作流模式').toBeTruthy()
  expect(after.status, '任务没跑到终态').toBe('DONE')
  const plan = JSON.parse(after.plan_json || '{}') as {
    steps?: { title: string; acceptance: string; instructions?: string }[]
  }
  expect(plan.steps?.length ?? 0, '任务没有计划步骤').toBe(1)
  // ⭐ 标题 = 用户写的那句 ⇒ 证明计划**不是**模型现编的
  expect(plan.steps![0].title).toBe(stepTitle)
  expect(plan.steps![0].instructions).toBe('先看工单再动手')

  return { taskId, employeeId: after.employee_id, stepTitle, taskTitle }
}

test.describe('自定义工作流模式（浏览器级）', () => {
  test('⭐⭐ 编工作流 → 用它建任务 → 任务按这套步骤跑 → 详情看得见步骤', async ({
    page,
    request,
  }) => {
    const { taskId, stepTitle } = await createWorkflowTask(page, request, Date.now())

    // ---------- 界面真相（任务台）：任务详情里亮出「计划步骤」卡 ----------
    await page.getByRole('button', { name: /刷\s*新/ }).first().click()
    await page.getByRole('row').filter({ hasText: `E2E 工作流任务` }).first().click()
    const planCard = page.getByTestId('task-plan-steps')
    await expect(planCard, '任务详情里没有「计划步骤」卡').toBeVisible({ timeout: 30_000 })
    await expect(planCard, '「计划步骤」卡里看不到用户写的那一步').toContainText(stepTitle)
    await expect(planCard, '「计划步骤」卡里看不到通过状态').toContainText('通过')
    void taskId
  })

  test('⭐⭐⭐ 员工侧也看得见步骤清单（执行者要知道这一步做什么）', async ({
    page,
    request,
  }) => {
    const { employeeId, stepTitle, taskTitle } = await createWorkflowTask(
      page,
      request,
      Date.now(),
    )

    // ---------- 进这个员工的工作台 → 任务页签 ----------
    await gotoEmployeeWorkspace(page, employeeId)
    await page.getByRole('tab', { name: /^任务 \(/ }).click()
    const panel = page.locator('.ant-tabs-tabpane-active')
    await expect(panel).toBeVisible({ timeout: 15_000 })

    const taskRow = panel.getByRole('row').filter({ hasText: taskTitle })
    await expect(taskRow, '员工工作台的任务列表里找不到刚建的任务').toBeVisible({
      timeout: 30_000,
    })
    await taskRow.click()

    // ---------- 界面真相（员工侧）：同一张「计划步骤」卡 ----------
    const planCard = page.getByTestId('task-plan-steps')
    await expect(planCard, '员工工作台的任务详情里没有「计划步骤」卡').toBeVisible({
      timeout: 30_000,
    })
    await expect(planCard, '员工侧看不到用户写的那一步').toContainText(stepTitle)
    await expect(planCard, '员工侧看不到步骤的执行情况').toContainText('通过')
  })
})
