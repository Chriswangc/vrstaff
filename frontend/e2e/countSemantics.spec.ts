/**
 * ============================================================
 * countSemantics.spec.ts — 全站「计数 / 信号」口径（浏览器级）
 * ============================================================
 *
 * ⭐⭐ 这一批(2026-10-30 批次 8-L)是**逐个数一遍全站计数口径**:
 *   关注「界面声称的集合」与「后端真实统计的范围」是否一致。
 *   探针实测(backend/tests/zzprobe_counts.py)抓到 4 个真缺陷:
 *
 *   ① 任务/审批徽标封顶在 50:
 *      GET /api/tasks 与 /api/approvals 是 limit=50 的裸 list, 无 total
 *      ⇒ 前端只能拿 .length 当"总数" ⇒ 真实 60 条时界面写「任务台 (50)」。
 *   ② trace「近 30 天」名不副实:
 *      trace 保留期只有 7 天 ⇒ 30 天窗口后 23 天恒为空。
 *   ③ 大盘「文档总数」两个口径: 大盘 4 / 文档页 3 (权限过滤不同)。
 *   ④ 大盘同屏三个"提问量"三个范围 (KPI 全量 / 趋势 30 天 / 热点采样 5000)。
 *
 * ⚠️⚠️ 为什么这三条要在**浏览器级**再钉一遍 (vitest / pytest 已经各有一层):
 *   那两层守的是"接口返回什么"与"组件读哪个字段"——
 *   **"界面上那个数到底是不是真的"只有浏览器看得见**。
 *   本文件守的是三件只有渲染后才成立的事:
 *     · 任务台页签上的数在**超过一页**时仍然不是封顶值(真造 60 条);
 *     · 观测页的窗口天数**来自后端**, 不是写死的 30;
 *     · 大盘的「文档总数」与文档管理页列出的行数是**同一个集合**。
 *
 * ⚠️ 为什么"审批徽标不封顶"**不在**浏览器级覆盖:
 *   要看出封顶得造 50+ 条待审批, 而每条审批单都得让一个任务真的跑到
 *   风险闸上(本机降级档一条 ~15-60s) ⇒ 造 50 条要跑一小时, 不可接受。
 *   ⇒ 这条性质由两层覆盖: vitest(mock total=137 读哪个字段) +
 *     pytest(真造 60 条审批单, 断言端点下发的 total)。
 *   **如实说明覆盖面**, 比"看起来全覆盖"诚实。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiGet, apiPost, apiDocuments, uploadProbeDocument, deleteProbeDocument } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 240_000 })

/**
 * 在**页面上下文里**带 token 调后端接口。
 *
 * ⚠️ 不用 `page.request`: 应用把 token 放在 localStorage, 由 api/client.ts
 *   手工拼 Authorization 头 —— page.request 不带这个头, 直接调会 401,
 *   于是"接口返回了 401"被误读成"接口返回了数据"(dashboard.spec.ts 同款)。
 */
async function fetchInPage<T>(page: Page, path: string): Promise<T> {
  return page.evaluate(async (p) => {
    const token = window.localStorage.getItem('vrstaff_access_token')
    const res = await fetch(p, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
    if (!res.ok) throw new Error(`${p} → ${res.status}`)
    return res.json()
  }, path)
}

/** 大盘的窗口元信息。 */
interface DashboardStats {
  window_days: number
  kpi: { doc_count: number; question_count: number }
}

test.describe('计数口径 · 任务台徽标（浏览器级）', () => {
  test('⭐⭐ 任务台页签的计数是后端**总数**, 超过一页时也不许封顶', async ({
    page,
    request,
  }) => {
    // ⭐ 真造 60 条 —— 少于 50 条的话, "封顶"与"没封顶"看起来一模一样,
    //   这条用例就什么也证明不了。
    //   ⚠️ 手工建的任务 due_at 为空 ⇒ 巡检的 scan_due 不会捡起它们
    //   (app/api/tasks.py::run_task 的注释写明), 所以这 60 条是**惰性**的,
    //   不会被自动执行, 也不会凭空造出审批单污染别的 spec。
    const N = 60
    for (let i = 0; i < N; i++) {
      await apiPost(request, '/api/tasks', {
        title: `E2E 计数探针 ${i}`,
        goal: '计数口径探针',
        acceptance_criteria: '仅用于把任务数推过 limit',
        employee_id: 'researcher',
      })
    }

    // 第二个独立来源: 后端自己说的总数
    const body = await apiGet<{ tasks: unknown[]; total: number }>(request, '/api/tasks')
    expect(
      body.total,
      `前置条件不成立: 任务总数只有 ${body.total}, 没超过 limit(50) ⇒ ` +
        '这条用例证明不了"封顶"这件事, 必须让它红而不是假装绿',
    ).toBeGreaterThan(50)

    await page.goto('/')
    await gotoView(page, 'tasks')
    const tab = page.getByRole('tab', { name: /^任务台/ })
    await expect(tab).toBeVisible({ timeout: 30_000 })

    // ⭐⭐⭐ 2026-10-31 批次 8-U: 这里原先是**读一次** innerText 再断言 ——
    //   而页签的计数是**异步**到位的(store.tasksTotal 在 /api/tasks 返回后才变)。
    //   ⇒ 页签先以「任务台 (0)」渲染出来, 断言读到的就是那个 0 ⇒ **假红**。
    //   (实测: 2026-10-31 片 5 首跑红「任务台 (0), 后端 total 是 60」,
    //    单独复跑 4 passed ⇒ 机器负载重时就会踩到。)
    // ⇒ 修法: 用**会重试**的断言等到真值出现, 而不是读一次。
    await expect(
      tab,
      `任务台页签最终应显示后端总数 (${body.total}), 但显示成了别的数 ⇒ 界面显示的不是总数`,
    ).toContainText(`(${body.total})`, { timeout: 30_000 })

    // ⭐⭐ 顺序**不能反**: 上面那条先把文本**等定**在真值上, 这条否定断言
    //   才有意义 —— 若先跑否定断言, 它会在文本还是「(0)」时就"通过"(空跑)。
    await expect(tab, `页签上出现了封顶值 50(实际后端 total=${body.total})`).not.toContainText(
      '(50)',
    )
  })
})

test.describe('计数口径 · 窗口天数（浏览器级）', () => {
  test('⭐ trace 的窗口天数来自后端, 不是写死的 30 天', async ({ page }) => {
    await page.goto('/')
    const summary = await fetchInPage<{ window_days: number }>(page, '/api/traces/summary')
    expect(
      summary.window_days,
      '后端没下发 window_days —— 前端就只能写死, 那正是本条要消灭的东西',
    ).toBeGreaterThan(0)

    await gotoView(page, 'observability')
    const card = page.getByTestId('trace-summary')
    await expect(card).toBeVisible({ timeout: 30_000 })
    await expect(card).toContainText(`运行数 (${summary.window_days}d)`, { timeout: 30_000 })
  })

  test('⭐ 大盘的「近 N 天」文案等于后端下发的窗口天数', async ({ page }) => {
    await page.goto('/')
    const stats = await fetchInPage<DashboardStats>(page, '/api/dashboard/stats')

    await gotoView(page, 'dashboard')
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })
    await expect(
      page.getByText(`近 ${stats.window_days} 天提问趋势`),
      '大盘的窗口文案与后端下发的 window_days 对不上',
    ).toBeVisible({ timeout: 30_000 })
  })
})

test.describe('计数口径 · 大盘与文档页同源（浏览器级）', () => {
  test('⭐⭐ 大盘的「文档总数」与文档管理页列出的文档是**同一个集合**', async ({
    page,
    request,
  }) => {
    // ⭐ 先造一份文档 —— 隔离后端里本来一份文档都没有,
    //   "0 === 0" 的同源断言什么也证明不了。
    const probe = await uploadProbeDocument(
      request,
      `e2e-countsem-${Date.now()}.md`,
      '# 计数口径探针\n\n唯一标识串: COUNT-7731。\n\n## 报销流程\n\n1. 填单 2. 主管审批。\n',
    )

    try {
      await page.goto('/')
      const stats = await fetchInPage<DashboardStats>(page, '/api/dashboard/stats')

      await gotoView(page, 'dashboard')
      await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({
        timeout: 90_000,
      })

      // ⭐ 界面上那张 KPI 卡的数
      const card = page.locator('.ant-statistic').filter({ hasText: '文档总数' })
      await expect(card).toBeVisible({ timeout: 30_000 })
      // ⭐⭐ 8-W: KPI 上的数是**异步到位**的 (大盘接口回来之后才写进去) ——
      //   读一次就判会拿到占位值(0 / -) ⇒ **假红**。
      //   ⇒ 用会**重试**的 poll 判, 顺带把 NaN 也一起处理掉(-1 永远不等于真实值)。
      let shown = -1
      await expect
        .poll(
          async () => {
            const t = (await card.innerText()) || ''
            const n = Number(t.match(/\d+/)?.[0])
            shown = Number.isNaN(n) ? -1 : n
            return shown
          },
          { timeout: 30_000 },
        )
        .toBe(stats.kpi.doc_count)

      // ⭐ 第二个独立来源: 文档接口本身(权限过滤后的可见集合)
      const docs = await apiDocuments(request)
      expect(
        shown,
        `大盘写 ${shown} 份文档, 而文档接口只给 ${docs.length} 份 ⇒ 两个「文档总数」`,
      ).toBe(docs.length)

      // ⭐ 第三个来源: 真实 UI 里文档管理页列了几行
      await gotoView(page, 'docs')
      const drawer = page.getByTestId('app-drawer-document')
      await expect(drawer).toBeVisible({ timeout: 20_000 })
      // ⚠️⚠️ 必须按 `tr[data-doc-row-id]` 数, **不能**数 `.ant-table-tbody tr`:
      //   空表时 antd 仍会渲染**一行占位**(placeholder) ⇒ 数 tbody 行数
      //   会把"0 份文档"读成"1 份文档" —— 实测踩过: 大盘写 0,
      //   tbody 行数是 1, 于是断言红了, 而真相是"两边都是 0, 我数错了东西"。
      //   `data-doc-row-id` 是**真实行**才有的语义锚点(行上带着文档 id)。
      const rows = await drawer.locator('tr[data-doc-row-id]').count()
      expect(
        rows,
        `文档管理页列了 ${rows} 行, 大盘写 ${shown} 份 ⇒ 两个视图不是同一个集合`,
      ).toBe(shown)

      // ⭐⭐ 而且这份探针文档必须**真的被算进**总数 ——
      //   哪怕它导入失败(status=error): 它确实在知识库里, 带"失败"徽标,
      //   从"文档总数"里抠掉会让大盘与文档页留下两个同名不同义的数,
      //   还会让失败在大盘上彻底隐身(8-L 明确废弃了那个过滤)。
      expect(
        docs.some((d) => d.id === probe.id),
        '探针文档不在文档接口的返回里 —— 同源断言的前提不成立',
      ).toBe(true)
    } finally {
      await deleteProbeDocument(request, probe.id)
    }
  })
})
