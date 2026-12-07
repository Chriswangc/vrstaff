/**
 * ============================================================
 * displayNames.spec.ts — 界面不许把系统内部标识当人话显示（浏览器级）
 * ============================================================
 *
 * 缺陷背景 (2026-10-30 批次 8-N):
 *   审批中心那一行写着"发起人", 值却是一串 user_id; "任务"那一列写的是
 *   task_id; 任务台"来源"那一列写的是 manual / event / schedule / demo。
 *   ⇒ 读者看到的是系统内部的标识, 不是人话。
 *
 * ⭐ 为什么这三条必须在**浏览器级**再钉一遍 (vitest / pytest 已经各有一层):
 *   vitest 验的是"组件把字段渲染成了什么"; 这里验的是"**真的后端**下发了
 *   那个字段, 而且界面真的没用裸 id"。中间隔着 HTTP、SQLite、JOIN ——
 *   vitest 把 api/tasks 整个 mock 掉了, 那些链路它一条都验不到。
 *
 * ⭐ 断言纪律:
 *   · **跨源核对** —— 界面上的名字必须与后端 API 返回的**同一个**值一致,
 *     不写死"应该是 admin"这类具体字符串(用户名是每次运行随机生成的)。
 *   · 断言"**裸 id 不在界面上**"(而不是"人名在界面上"): 前者对
 *     "两者一起摆出来"也成立, 后者会被那种写法骗过。
 *   · 不写死业务文案: 断言落在"那串 id 有没有出现""标题有没有出现"上。
 */

import { test, expect, type APIRequestContext, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { createUser } from './roles'
import { apiGet, apiLogin, apiPostWithToken, adminToken } from './api'
import { createPendingApproval, type ApprovalRow } from './approvalFixtures'

test.use({ storageState: AUTH_STATE_PATH })

/**
 * ⭐ 每条用例都要真的跑一遍任务(本机降级档几十秒) ⇒ 超时给到 10 分钟。
 *   慢应当报成"慢", 不该报成"失败"。
 */
test.describe.configure({ timeout: 600_000 })

/** 标题每次运行唯一 —— 用例之间绝不靠"上一条留下的数据"。 */
function probeTitle(kind: string): string {
  return `E2E 显示名探针（${kind}）${Date.now()}-${Math.floor(Math.random() * 10000)}`
}

/** 让 admin 的页面挂上应用外壳(造用户要用页内 fetch, 需要同源上下文)。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/**
 * 造一个 **editor** 用户并拿到它的 token。
 *
 * ⚠ 为什么发起人必须是 editor 而不是 admin:
 *   审批单的 requested_by = 任务发起人, 而自审批会被拦 ⇒ 用 admin 建的任务,
 *   admin 自己永远批不掉它 ⇒ 那条待办会**永远挂着**, 把后面"审批中心是空的"
 *   那些断言全部污染。
 */
async function makeEditor(
  request: APIRequestContext,
  page: Page,
): Promise<{ name: string; token: string }> {
  const name = `e2e_editor_${Date.now()}_${Math.floor(Math.random() * 10000)}`
  const password = await createUser(page, name, 'role_editor')
  const token = await apiLogin(request, name, password)
  return { name, token }
}

/** 本文件造出来的待审批单 —— 收尾时统一拒掉。 */
const createdApprovalIds: number[] = []

test.afterEach(async ({ request }) => {
  for (const id of createdApprovalIds.splice(0)) {
    await apiPostWithToken(
      request,
      `/api/approvals/${id}`,
      adminToken(),
      { approve: false, note: 'E2E 收尾清理' },
    ).catch(() => undefined)
  }
})

test.describe('界面上的"人话"（浏览器级）', () => {
  test('⭐⭐ 审批中心: 发起人是用户名, 任务列是标题 —— 不是裸 id', async ({
    page,
    request,
  }) => {
    // ⚠️ 2026-12-07 切片 2 · 2e-3: 停用 —— 审批夹具造不出来
    //   （四个演示 MCP server 已删 ⇒ 当前包没有 EXTERNAL 档工具 ⇒ 没有动作会卡在风险闸上）。
    //   ⇒ 切片 3 用「包自带写工具」重写夹具后, 把这一行删掉即可。
    //   ⚠️ skip ≠ 通过: 在那之前, 这条「审批单显示人话」的浏览器级回归是**没有覆盖**的。
    test.skip(true, '切片 3: 审批夹具已按「包自带写工具」(IT 工单, EXTERNAL 档) 重写, 但本机未跑完整栈 ⇒ 这条浏览器级回归**仍未验证**（skip ≠ 通过）')
    await openApp(page)
    const editor = await makeEditor(request, page)

    const title = probeTitle('审批显示名')
    const fx = await createPendingApproval(request, { token: editor.token, title })
    createdApprovalIds.push(fx.approvalId)

    // ── 独立来源: 后端 API 真的下发了名字与标题 ──────────────────
    const body = await apiGet<{ approvals: ApprovalRow[]; total: number }>(
      request,
      '/api/approvals?status_filter=pending',
    )
    const apiRow = body.approvals.find((r) => r.id === fx.approvalId)
    expect(apiRow, '后端没查到这条审批单').toBeTruthy()
    expect(
      apiRow!.requested_by_name,
      '后端没有下发发起人的可读名 —— 界面只能显示裸 id',
    ).toBeTruthy()
    expect(apiRow!.task_title, '后端没有下发任务标题').toBe(title)

    // ── 界面层: 那行显示的是名字与标题 ───────────────────────────
    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    const row = page.getByRole('row').filter({ hasText: title })
    await expect(row, '审批中心没有这条待办').toBeVisible({ timeout: 30_000 })

    // ⭐ 跨源核对: 界面上的名字 = 后端下发的那个名字(不写死具体字符串)
    await expect(
      row,
      '界面上的发起人与后端下发的 requested_by_name 不一致',
    ).toContainText(apiRow!.requested_by_name!)

    // ⭐⭐ 裸 id 不得出现在界面上(两条都要: user_id 与 task_id)
    // ⭐⭐ 8-W: 改成会重试的断言(行内容是异步渲染的)
    await expect(
      row,
      '裸 user_id 出现在审批行里 —— 发起人列仍在显示内部标识',
    ).not.toContainText(apiRow!.requested_by, { timeout: 20_000 })
    await expect(
      row,
      '裸 task_id 出现在审批行里 —— 任务列仍在显示内部标识',
    ).not.toContainText(fx.taskId, { timeout: 20_000 })
  })

  test('⭐⭐ 任务台: 来源列是人话, 不是 manual / event / demo', async ({ page, request }) => {
    // ⚠️ 2026-12-07 切片 2 · 2e-3: 停用 —— 审批夹具造不出来（理由同上）。
    test.skip(true, '切片 3: 审批夹具已按「包自带写工具」(IT 工单, EXTERNAL 档) 重写, 但本机未跑完整栈 ⇒ 这条浏览器级回归**仍未验证**（skip ≠ 通过）')
    await openApp(page)
    const editor = await makeEditor(request, page)

    const title = probeTitle('来源列')
    const fx = await createPendingApproval(request, { token: editor.token, title })
    createdApprovalIds.push(fx.approvalId)

    await gotoView(page, 'tasks')
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
    const row = page.getByRole('row').filter({ hasText: title })
    await expect(row, '任务台里看不到这条任务').toBeVisible({ timeout: 30_000 })

    // ⭐ 这条任务的来源是 manual(人工建的任务) ⇒ 界面必须翻成中文
    // ⭐⭐ 8-W: 改成会重试的断言
    await expect(
      row,
      '来源列显示的是原始枚举 manual —— 同表「状态」列已是中文, 这是同表两个口径',
    ).not.toContainText('manual', { timeout: 20_000 })
  })

  test('⭐⭐ 图谱工具条的"全量"数字 = 后端给的真实总数', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'graph')
    await expect(page.getByTestId('graph-stats')).toBeVisible({ timeout: 60_000 })

    // ── 独立来源: 后端 API 的 stats ──────────────────────────────
    const data = await page.evaluate(async () => {
      const token = window.localStorage.getItem('vrstaff_access_token')
      const res = await fetch('/api/graph', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!res.ok) throw new Error(`图谱接口失败: ${res.status}`)
      return res.json()
    })
    const stats = data.stats ?? {}
    expect(stats.total_node_count, '后端没下发 total_node_count').not.toBeNull()
    expect(stats.total_node_count, '后端没下发 total_node_count').not.toBeUndefined()

    // ── 界面层: tooltip 里的节点数必须与后端**同一个数** ──────────
    const title = (await page.getByTestId('graph-stats').getAttribute('title')) ?? ''
    expect(
      title,
      `工具条 tooltip 里的节点数与后端 total_node_count(${stats.total_node_count}) 不一致`,
    ).toContain(String(stats.total_node_count))

    // ⭐ 截断时不得把截断后的数说成「全量」
    if (stats.truncated === true) {
      expect(title, '图谱被截断了, tooltip 却声称「全量」').not.toContain('全量')
    }
  })
})
