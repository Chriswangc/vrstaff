/**
 * ============================================================
 * observability.spec.ts — 虚拟员工 · 观测页（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   观测页是双模块 IA 里**唯一一条专属浏览器级覆盖为零**的画布 ——
 *   改动之前, 整个 view 只有跨视图烟测里的一行 landmark 断言:
 *     await expect(page.getByTestId('trace-summary')).toBeVisible()
 *   也就是说: "这个元素在" 就是全部的验收标准。页签能不能切、
 *   汇总数字对不对、查一个不存在的 run 会怎样、演示档有没有挂角标 ——
 *   一条都没人守。
 *
 * ⚠️ 页面里有**两档**数据, 必须分清:
 *   · 真实档: Trace 链路 / 运行大盘 / FinOps 账单 (都走后端端点)
 *   · 演示档: 黄金评测集 / 守卫报表 (后端没有查询端点, 数字是提交态快照)
 *   演示档**必须挂 DemoBadge** —— 把演示数据当真实数据展示, 比不展示更糟
 *   (项目纪律, 守卫 demoBadgeGuard.test.tsx 已在单测层守着)。
 *
 * ⚠️ 断言纪律:
 *   · 汇总数字与 /api/traces/summary **交叉核对**(两个独立来源)
 *   · 不写死中文文案: 页签标签来自 views.ts 的常量, 但用例按**可访问名**定位
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 120_000 })

const __dirname = fileURLToPath(new URL('.', import.meta.url))

/**
 * ⭐ 批次 8-S: 「用例总数」的**推导侧来源** —— 金标集真值。
 *
 * ⚠️ **不写死 48**: 写死就是在造第二份真相源 —— 金标集一改, 这条用例
 *   就会变成"产品坏了"的红, 而真因是测试自己陈旧了 (8-L 的同款教训:
 *   窗口天数写死 '30d' 那条, 窗口一改就假红)。
 *   ⇒ 现读**包**声明的黄金集 (packs/it_support/eval/golden.yaml), 与面板上的数字**对账**。
 */
const GOLDEN_YAML = resolve(
  __dirname,
  '..',
  '..',
  'packs',
  'it_support',
  'eval',
  'golden.yaml',
)
/** frontend/tests 目录 —— 面板点名的守卫文件必须真的在这里面。 */
const FRONTEND_TESTS = resolve(__dirname, '..', 'tests')

/**
 * ⭐ 读 `meta.total` 标量(前端没有 yaml 解析器);
 *   该标量与**实际条数**的一致性由后端守卫守着。
 */
function goldenTruth(): number {
  const text = readFileSync(GOLDEN_YAML, 'utf-8')
  const m = text.match(/^\s*total:\s*(\d+)\s*$/m)
  if (!m) throw new Error(`没读到 ${GOLDEN_YAML} 的 meta.total ⇒ 判据失明`)
  return Number(m[1])
}

/**
 * 渲染文本里抽出的**文件名** (`.ts` / `.tsx`)。
 *
 * ⭐⭐ 为什么**不**限定成 `*.test.ts(x)`:
 *   那样写的话, 一个写成 `dagCanvas.spec.tsx` 的行**根本抽不出来**
 *   ⇒ 这一层对它**完全失明** ⇒ 面板上可以挂着一个"不存在的文件名"而无人报错。
 *   ⇒ 这里抽**所有** `.ts`/`.tsx` 名字, 再要求它们都在 `frontend/tests` 下
 *   (面板是**守卫报表** ⇒ 它点名的每个文件都应该是那里的守卫文件)。
 */
function guardFilesIn(text: string): string[] {
  return Array.from(new Set(text.match(/[A-Za-z0-9_.-]+\.tsx?/g) ?? []))
}

interface TracesSummary {
  runs: number
  llm_calls: number
  errors: number
  tokens_in: number
  tokens_out: number
  /**
   * ⭐ 实际覆盖的窗口天数 (2026-10-30 批次 8-L)。
   *
   * ⚠️ 为什么这里不许写死 "30d": trace 保留期默认 7 天, 30 天窗口的后 23 天
   *   **恒为空** —— 界面写「近 30 天」是不实的(8-L 修掉的正是这个)。
   *   ⇒ 断言必须跟着**后端下发的窗口**走, 否则这条用例自己就成了第二份真相源
   *   (实测: 写死 '运行数 (30d)' 的那条在窗口改成 7 天后当场变红)。
   */
  window_days: number
}

/** 打开观测页并等 Trace 面板落地。 */
async function openObservability(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'observability')
  await expect(page.getByTestId('trace-summary')).toBeVisible({ timeout: 30_000 })
}

/** 点观测页的页签 (Segmented)。 */
async function switchTab(page: Page, label: string): Promise<void> {
  await page.getByText(label, { exact: true }).first().click()
}

test.describe('观测页 · 页签（浏览器级）', () => {
  test('⭐ 五个页签都在, 且每个页签真的换出各自的内容', async ({ page }) => {
    await openObservability(page)

    // Trace 链路 (默认)
    await expect(page.getByTestId('trace-summary')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByTestId('trace-run-input')).toBeVisible({ timeout: 10_000 })

    // 运行大盘 (深链: 画布不变, 只切页签)
    await switchTab(page, '运行大盘')
    await expect(page.getByTestId('trace-summary'), '切到运行大盘后 Trace 面板还在').toBeHidden({
      timeout: 20_000,
    })

    // FinOps 账单
    await switchTab(page, 'FinOps 账单')
    await expect(page.getByTestId('trace-summary')).toBeHidden({ timeout: 20_000 })

    // 黄金评测集 / 守卫报表 —— 各自有专属面板
    await switchTab(page, '黄金评测集')
    await expect(page.getByTestId('golden-set-panel')).toBeVisible({ timeout: 20_000 })
    await switchTab(page, '守卫报表')
    await expect(page.getByTestId('guards-panel')).toBeVisible({ timeout: 20_000 })
  })

  test('⭐ 汇总数字与后端一致(两个独立来源交叉核对)', async ({ page, request }) => {
    await openObservability(page)

    const summary = await apiGet<TracesSummary>(request, '/api/traces/summary')
    const card = page
      // ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P1-5): 指标卡按语义分 **2 组 × 4 张** ⇒
      //   「运行数」不再是 trace-summary 的**直接子节点**了 (中间隔了一层组)。
      //   ⇒ 定位改用**每张卡的稳定 testid** (trace-metric-<key>), 不靠 DOM 层级 ——
      //   层级是实现, testid 是语义 (同 drawer's 教训: 钉语义不钉写法)。
      .locator('[data-testid="trace-metric-runs"]')
      // ⭐ 窗口天数读**后端下发的那个值**, 不写死 "30d" (见上面的说明)
      .filter({ hasText: `运行数 (${summary.window_days}d)` })
      .first()
    await expect(card, '汇总区没有"运行数"这张卡').toBeVisible({ timeout: 15_000 })
    await expect(card).toContainText(String(summary.runs), { timeout: 10_000 })
  })

  test('⭐ 查一个不存在的 run → 明确说明, 不是静默空白', async ({ page }) => {
    await openObservability(page)

    const input = page.getByTestId('trace-run-input')
    await input.fill('run_does_not_exist_e2e')
    await input.press('Enter')

    // ⭐⭐ 后端对不存在的 run_id 回的是 200 + 空 spans ⇒ 前端如果照着渲染,
    //   出来的是**一片空白**的代码框 —— 用户分不清"这个 run 没有 span"
    //   与"这个 run 根本不存在"。
    //   ⇒ 判据: 界面必须**说一句话**(不写死是哪句 —— 后端文案会变),
    //     而且那个空代码框不许出现。
    const empty = page.getByTestId('trace-run-empty')
    await expect(empty, '查不到 run 却没有任何说明(用户以为查对了)').toBeVisible({
      timeout: 20_000,
    })
    // ⭐⭐ 8-W: 用会**重试**的断言判"说明非空"(读一次判长度会在文案还没渲染时假红)
    await expect(empty, '查不到 run 却只给了一句空壳说明').not.toBeEmpty({ timeout: 20_000 })

    // 空的 span 面板不许出现(那才是"静默空白")
    await expect(page.locator('.code-pane, .codepane')).toHaveCount(0, { timeout: 10_000 })
  })

  test('⭐ 演示档面板必须挂 DemoBadge, 真实档不许挂', async ({ page }) => {
    await openObservability(page)

    // Trace 链路是真实档 —— 不许有演示角标
    await expect(page.getByTestId('demo-badge')).toHaveCount(0, { timeout: 10_000 })

    // 黄金评测集 / 守卫报表是演示档 —— 必须有角标
    await switchTab(page, '黄金评测集')
    await expect(
      page.getByTestId('demo-badge'),
      '黄金评测集是演示档快照, 却没挂 DemoBadge —— 演示数据被当成了真实数据',
    ).toBeVisible({ timeout: 15_000 })

    await switchTab(page, '守卫报表')
    await expect(page.getByTestId('demo-badge')).toBeVisible({ timeout: 15_000 })
  })

  test('⭐ 观测页加载过程中不产生控制台错误 / 页面异常', async ({ page }) => {
    const errors: string[] = []
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text())
    })
    page.on('pageerror', (e) => errors.push(String(e)))

    await openObservability(page)
    await switchTab(page, '守卫报表')
    await expect(page.getByTestId('guards-panel')).toBeVisible({ timeout: 20_000 })

    expect(errors, `控制台有错误:\n${errors.join('\n')}`).toEqual([])
  })
})

/**
 * ============================================================
 * 8-S: 演示档面板**宣称的东西必须是真的**
 * ============================================================
 *
 * 批次 8-S (2026-10-31) 在这个面板上坐实三条活缺陷:
 *   · **G-52** 守卫报表点名了一个**根本不存在的守卫文件**
 *     (`demoBadgeGuard.test.ts` —— 真身是 `.tsx`);
 *   · **G-53** 面板转述的是那个守卫**早已不守**的性质
 *     (「右下角浮动消息面板存在性」vs 现在的「FAB / 通知抽屉 / 点通知不跳页」);
 *   · **G-54** 「用例总数」这个数字**没有任何守卫覆盖**
 *     (注释里那句「有 docs 守卫钉着」是假的 —— 那个守卫不覆盖这一份)。
 *
 * ⚠️ 本块守的是**真实浏览器里渲染出来的那个面板**, 不是源码常量:
 *   源码层 (backend/tests/test_observability_snapshot_truth.py) 守常量,
 *   vitest 层 (frontend/tests/observabilitySnapshot.test.tsx) 守 jsdom 渲染,
 *   这里守真实浏览器 ⇒ 三层互相独立, 互不顶替。
 *
 * ⚠️ 断言纪律:
 *   · 「用例总数」**不写死**: 真值现读 packs/it_support/eval/golden.yaml 的
 *     `meta.total` 标量（⇒ 金标集变了它自动跟着变, 不会假红; 也不用在浏览器里数）。
 *   · 守卫文件名**从渲染结果里正则抽**, 再与 frontend/tests 的目录清单对账
 *     ⇒ 面板上写的每个文件名都必须真实存在。
 */
test.describe('观测页 · 演示档快照必须是真的（浏览器级）', () => {
  test('⭐⭐ 黄金评测集面板上的「用例总数」== 金标集真值(现读, 不写死)', async ({ page }) => {
    await openObservability(page)
    await switchTab(page, '黄金评测集')
    await expect(page.getByTestId('golden-set-panel')).toBeVisible({ timeout: 20_000 })

    const value = page.getByTestId('golden-metric-value-total')
    await expect(value, '黄金评测集面板上没有「用例总数」这张卡').toBeVisible({ timeout: 15_000 })
    await expect(value).toHaveText(String(goldenTruth()), { timeout: 10_000 })
  })

  test('⭐⭐ 守卫报表里渲染出来的每个守卫文件都真实存在', async ({ page }) => {
    await openObservability(page)
    await switchTab(page, '守卫报表')
    const panel = page.getByTestId('guards-panel')
    await expect(panel).toBeVisible({ timeout: 20_000 })

    // ⭐⭐ 8-W: 面板里的守卫文件名是**异步到位**的 (报告接口回来之后才写进去) ——
    //   读一次就判会拿到空面板 ⇒ **假红**(而且是"空判据假绿"的反面: 空判据假红)。
    //   ⇒ 用会重试的 poll, 等面板里真的出现守卫文件。
    let named: string[] = []
    await expect
      .poll(
        async () => {
          const text = (await panel.innerText()) || ''
          named = guardFilesIn(text)
          return named.length
        },
        { timeout: 30_000, message: '守卫报表一个守卫文件都没渲染出来 ⇒ 面板是空的' },
      )
      .toBeGreaterThan(0)

    const real = new Set(readdirSync(FRONTEND_TESTS))
    const missing = named.filter((f) => !real.has(f))
    expect(
      missing,
      `面板点名了不存在的守卫文件 ⇒ 面板展示的是一个不存在的守卫: ${missing.join(', ')}`,
    ).toEqual([])
  })
})
