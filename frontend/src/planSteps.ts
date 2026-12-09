/**
 * ============================================================
 * planSteps.ts — 计划步骤（`tasks.plan_json`）的解析
 * ============================================================
 *
 * ⭐⭐ 为什么单独一个模块（而不是放进 `api/tasks.ts`）:
 *   `api/tasks.ts` 被既有测试**整块 mock**（`vi.mock('../src/api/tasks')`）
 *   ⇒ 往它身上加新导出 ⇒ 那些 mock 里没有这个导出 ⇒ 渲染直接炸
 *   （实测 9 个测试文件 / 32 条用例连环红，症状是"组件渲染失败"，
 *     真因是"mock 与真实模块的导出面不一致"）。
 *   ⇒ 与 `degradations.ts` 同款做法: **解析类纯函数单独成模块**。
 *
 * ⭐ 解析的**唯一职责**是把「读不出来」与「没有步骤」分开 ——
 *   两者在数据上都可能表现为"空", 但界面必须说不同的话。
 */

/** 计划里的一步。 */
export interface PlanStepItem {
  index: number
  title: string
  acceptance: string
  /** 执行说明（工作流模式才有；自动计划为空串） */
  instructions?: string
  /** pending | running | passed | failed */
  status: string
  summary?: string
}

/**
 * ⭐ 解析结果 —— **可判别的两种结局**。
 *
 * ⚠️ 为什么不做成「返回空数组」: 空数组会让「计划还没生成 / 计划读坏了」
 *   在界面上**同形**（都画成"没有步骤"）⇒ 用户以为任务没计划，
 *   真相可能是计划字段坏了。所以这里返回两种可区分的结果。
 */
export type PlanParse =
  | { ok: true; steps: PlanStepItem[] }
  | { ok: false; reason: string }

export function parsePlanSteps(planJson: string | null | undefined): PlanParse {
  if (!planJson || !planJson.trim()) {
    return { ok: true, steps: [] }
  }
  let raw: unknown
  try {
    raw = JSON.parse(planJson)
  } catch {
    return { ok: false, reason: '计划读不出来（字段不是合法 JSON）' }
  }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { ok: false, reason: '计划读不出来（字段不是对象）' }
  }
  const stepsRaw = (raw as { steps?: unknown }).steps
  if (stepsRaw === undefined) {
    return { ok: true, steps: [] }
  }
  if (!Array.isArray(stepsRaw)) {
    return { ok: false, reason: '计划读不出来（steps 不是列表）' }
  }
  const steps: PlanStepItem[] = []
  for (const s of stepsRaw) {
    if (!s || typeof s !== 'object') continue
    const item = s as Record<string, unknown>
    steps.push({
      index: Number(item.index ?? steps.length + 1),
      title: String(item.title ?? ''),
      acceptance: String(item.acceptance ?? ''),
      instructions: String(item.instructions ?? ''),
      status: String(item.status ?? 'pending'),
      summary: String(item.summary ?? ''),
    })
  }
  return { ok: true, steps }
}
