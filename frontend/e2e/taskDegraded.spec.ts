/**
 * ============================================================
 * taskDegraded.spec.ts — 任务路径的降级 → 任务卡真的亮出「有降级」（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   切片 4 · 4-16 给任务路径补上了降级的**产出方**（每步产出 + 每步落库）
 *   ⇒ 「有降级」标记在真实任务上**第一次有数据**了。
 *   但「有数据」≠「界面会亮」⇒ 这条用例是那最后一环的**浏览器级证据**。
 *
 * ⭐ 为什么它**按事实 skip**（而不是恒真停用）:
 *   降级来自「向量路不可用」⇒ 隔离环境**不挂模型目录**时才会发生
 *   （挂了就走向量路 ⇒ 没有降级 ⇒ 本用例不适用）。
 *   ⇒ 判据用 globalSetup 交出来的 `E2E_RETRIEVAL_AVAILABLE` ——
 *     它探的是**隔离目录**里的模型权重（不是开发目录）⇒ 与后端真正用的那份一致。
 *
 * ⚠ 工作者为什么**会去检索**（否则这条用例根本造不出降级）:
 *   默认剧本里 `finish_step` 排在 `knowledge_search` **前面** ⇒ 工作者的请求
 *   一定先命中 `finish_step` ⇒ 工作者**从不检索** ⇒ 任务路径上永远观察不到降级。
 *   ⇒ 浏览器级桥接里给「目标带 KB 口令」的任务加了一条**排最前**的检索剧本
 *     （`fake_llm_bridge.py`；口令由后端常量单一交出 ⇒ 用例侧**不复制**）。
 *
 * ⭐ 断言落在**两个独立来源**上（项目纪律）:
 *   后端真相 = `GET /api/tasks/{id}` 的 `result_json.degradations`；
 *   界面真相 = 那一行的「有降级」标记。
 *   只断言界面 = 断言自己；只断言接口 = 没验到界面。
 */

import { test, expect } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiGet, apiPost } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 600_000 })

/** 检索口令 —— 后端常量 → 端口文件 → globalSetup → 环境变量（**不复制**）。 */
const KB_TRIGGER = process.env.E2E_KB_TRIGGER ?? ''

interface TaskRow {
  task_id: string
  title: string
  status: string
  result_json: string | null
}

test.describe('任务路径的降级（浏览器级）', () => {
  test.skip(
    process.env.E2E_RETRIEVAL_AVAILABLE === '1',
    '向量路可用（隔离环境挂了模型目录）⇒ 检索不降级 ⇒ 本环境不产生「检索降级」，' +
      '本用例不适用（环境事实，不是被测行为）',
  )

  test('⭐⭐ 真实任务检索降级 ⇒ 任务卡亮出「有降级」标记', async ({ page, request }) => {
    const title = `E2E 降级探针 ${Date.now()}`
    const goal = `${KB_TRIGGER} 请查询报销流程并给出结论`

    // ---------- 1. 建任务（造夹具走 API；被测行为仍走真实 UI） ----------
    const created = await apiPost<{ task_id: string }>(request, '/api/tasks', {
      title,
      goal,
      acceptance_criteria: '给出结论',
      employee_id: 'it_support',
    })
    const taskId = created.task_id

    // ---------- 2. 运行它（真的进 harness：规划 → 工作者 → 验收 → 收敛） ----------
    // ⚠ 显式给足超时：这条 POST 会同步跑完整个 harness（降级档 ~15-60s），
    //   用默认的 30s 会变成「造夹具失败」，而症状是"降级没出现"，极像产品缺陷。
    await apiPost(request, `/api/tasks/${taskId}/run`, undefined, { timeout: 300_000 })

    // ---------- 3. 后端真相：任务结果里真的带着降级明细 ----------
    const task = await apiGet<TaskRow>(request, `/api/tasks/${taskId}`)
    expect(task.status, '任务没跑到「已完成」⇒ 降级无从谈起').toBe('DONE')
    const parsed = JSON.parse(task.result_json || '{}') as {
      degradations?: { stage?: string; reason?: string }[]
    }
    const degradations = parsed.degradations ?? []
    expect(
      degradations.length,
      '任务结果里没有降级明细 ⇒ 任务路径的降级产出方没工作',
    ).toBeGreaterThan(0)
    expect(degradations[0].stage, '降级不是「检索」这一档 ⇒ 口径不对').toBe('retrieval')

    // ---------- 4. 界面真相：那一行真的亮出「有降级」标记 ----------
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await gotoView(page, 'tasks')

    const row = page.getByRole('row').filter({ hasText: title })
    await expect(row, '任务台里找不到这条任务').toBeVisible({ timeout: 30_000 })
    await expect(row).toContainText('已完成', { timeout: 30_000 })
    await expect(
      row.getByTestId('task-degraded-badge'),
      '任务完成了但「有降级」标记没亮 ⇒ 降级有数据却没到界面上',
    ).toBeVisible({ timeout: 30_000 })
  })
})
