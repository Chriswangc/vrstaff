/**
 * ============================================================
 * ontology.spec.ts — 语义页：本体契约保存 / 校验拒绝 / 对齐复核（浏览器级 · S5）
 * ============================================================
 *
 * ⚠️ 契约的**唯一真相源是仓库里的 `packs/equipment_ops/ontology.yaml`**
 *   （保存成功 = 真的写盘），所以本文件里的每条写用例都在 `afterEach` 里
 *   把原 YAML 通过契约 API **还原**（版本哈希回到原值）—— 测试不许给
 *   仓库与后续用例留残留。还原走 `PUT /api/ontology/contract`。
 *
 * 覆盖：
 *   1. 契约浏览：对象 / 关系 / 约束 / 动作 / 状态机 / 对齐（来自契约真值）
 *   2. ⭐ 保存修订：改 YAML（加一行注释）→ 保存 → 版本哈希变化 + 写盘生效
 *   3. 非法 YAML → 422 拒绝，原文件与版本保持不变（「拒绝加载不降级」）
 *   4. ⭐ 对齐复核：置信度与复核态可见；对待复核项点「批准」→ 版本变化
 *      （整条管线：校验 → 快照旧版 → 原子写 → 刷新缓存）
 */

import { test, expect, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { adminToken, apiGet } from './api'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 90_000 })

interface Bundle {
  version: string
  yaml: string
  contract: {
    objects?: unknown[]
    relations?: unknown[]
    constraints?: unknown[]
    actions?: unknown[]
    states?: Record<string, unknown>
    alignments?: { id: string; review?: string; confidence?: number }[]
  }
}

const CONTRACT_PATH = '/api/ontology/contract'

async function getBundle(request: APIRequestContext): Promise<Bundle> {
  return apiGet<Bundle>(request, CONTRACT_PATH)
}

/** 用契约 API 还原原 YAML（已是原样则不动）。 */
async function restoreOriginal(request: APIRequestContext, original: string): Promise<void> {
  const cur = await getBundle(request)
  if (cur.yaml === original) return
  const res = await request.put(CONTRACT_PATH, {
    headers: { Authorization: `Bearer ${adminToken()}` },
    data: { base_version: cur.version, yaml: original },
  })
  if (!res.ok()) {
    throw new Error(`还原契约失败: ${res.status()} ${await res.text()}`)
  }
}

/** 原 YAML（beforeAll 取一次；afterEach 据此还原）。 */
let originalYaml = ''

test.beforeAll(async ({ request }) => {
  originalYaml = (await getBundle(request)).yaml
})

test.afterEach(async ({ request }) => {
  await restoreOriginal(request, originalYaml)
})

test.describe('本体契约', () => {
  test('契约页展示对象 / 约束 / 动作 / 状态机 / 对齐计数（来自契约真值）', async ({ page, request }) => {
    const bundle = await getBundle(request)
    const c = bundle.contract
    await page.goto('/')
    await gotoView(page, 'ontology')
    await expect(page.getByTestId('ui-page-header').getByRole('heading', { name: '本体契约 · 对象与约束' })).toBeVisible({
      timeout: 20_000,
    })
    await expect(page.getByRole('tab', { name: `对象 (${c.objects?.length ?? 0})` })).toBeVisible()
    await expect(page.getByRole('tab', { name: `约束 (${c.constraints?.length ?? 0})` })).toBeVisible()
    await expect(page.getByRole('tab', { name: `动作 (${c.actions?.length ?? 0})` })).toBeVisible()
    await expect(
      page.getByRole('tab', { name: `状态机 (${Object.keys(c.states ?? {}).length})` }),
    ).toBeVisible()
    await expect(page.getByRole('tab', { name: `对齐 (${c.alignments?.length ?? 0})` })).toBeVisible()
  })

  test('⭐ 保存修订：改 YAML（加注释）→ 版本变化并写盘', async ({ page, request }) => {
    const before = await getBundle(request)
    const marker = `# e2e-save-${Date.now()}`
    const nextYaml = `${before.yaml.trimEnd()}\n${marker}\n`

    await page.goto('/')
    await gotoView(page, 'ontology')
    await page.getByRole('tab', { name: 'YAML 修订' }).click()
    const editor = page.getByLabel('本体契约 YAML')
    await expect(editor).toBeVisible({ timeout: 20_000 })
    await editor.fill(nextYaml)

    await page.getByRole('button', { name: /保存修订/ }).click()
    await expect
      .poll(async () => (await getBundle(request)).version, {
        timeout: 20_000,
        intervals: [500],
        message: '保存后版本哈希没有变化 —— 保存管线没生效',
      })
      .not.toBe(before.version)

    const after = await getBundle(request)
    expect(after.yaml).toContain(marker)
    expect(after.yaml, '保存后契约对象数变了 —— 注释不该影响契约语义').toBeTruthy()
    expect(after.contract.objects?.length).toBe(before.contract.objects?.length)
  })

  test('非法 YAML 被拒绝（页面如实报错，原版本不变）', async ({ page, request }) => {
    const before = await getBundle(request)

    await page.goto('/')
    await gotoView(page, 'ontology')
    await page.getByRole('tab', { name: 'YAML 修订' }).click()
    const editor = page.getByLabel('本体契约 YAML')
    await expect(editor).toBeVisible({ timeout: 20_000 })
    await editor.fill('objects: [unclosed')

    await page.getByRole('button', { name: /保存修订/ }).click()
    await expect(page.locator('.contract-error-note')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('.contract-error-note')).toContainText(/契约|校验|错误|校验未通过/)

    // 原文件没有被动过：版本哈希与 YAML 都是原值
    const after = await getBundle(request)
    expect(after.version, '非法契约不该改变版本').toBe(before.version)
    expect(after.yaml).toBe(before.yaml)
  })
})

test.describe('对齐复核', () => {
  test('对齐页展示置信度 + 复核态；对待复核项点「批准」→ 版本变化', async ({ page, request }) => {
    const before = await getBundle(request)
    const pending = (before.contract.alignments ?? []).find((a) => a.review === 'pending')
    test.skip(!pending, '契约里没有待复核的对齐映射 —— 跳过（不是通过）')

    await page.goto('/')
    await gotoView(page, 'alignments')
    await expect(page.getByTestId('ui-page-header').getByRole('heading', { name: '对齐复核' })).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('tr').filter({ hasText: pending!.id }).first()).toBeVisible({
      timeout: 20_000,
    })

    // 该行的「批准」按钮
    const row = page.locator('tr').filter({ hasText: pending!.id }).first()
    await row.getByRole('button', { name: /批\s*准/ }).click()

    await expect
      .poll(async () => (await getBundle(request)).version, {
        timeout: 20_000,
        intervals: [500],
        message: '点批准后契约版本没有变化 —— 复核没落盘',
      })
      .not.toBe(before.version)

    const after = await getBundle(request)
    const reviewed = (after.contract.alignments ?? []).find((a) => a.id === pending!.id)
    expect(reviewed?.review).toBe('approved')
  })
})
