/**
 * ============================================================
 * approvals.spec.ts — 审批中心（浏览器级）
 * ============================================================
 *
 * 守的是这套系统**最核心的那条安全承诺**:
 *   "干了要审批, 批完它自己接着干完" —— 而且**没批就绝对没干**。
 *
 * ── 2026-10-29 批次 8-F 之前, 浏览器层只覆盖了什么 ────────────────
 *   · workforce.spec.ts: 1 条 —— 没有待办时的空态
 *   · taskflow.spec.ts:  1 条 —— happy path(editor 发起 → admin 批 → 完成)
 *   ⇒ **全部避开了"没批之前到底有没有执行"这件事**。
 *   后端那侧其实守得很扎实(tests/tasks/test_approval*.py、
 *   tests/actions/test_resume.py、test_approval_seam_e2e.py),
 *   但"后端说没执行"与"业务系统里真的没发生"是两回事 ——
 *   后者只有**浏览器 + 真实链路**才验得到。
 *
 * ── 这批补的四条性质 ─────────────────────────────────────────────
 *   ① 无权 ≠ 没有待办 (403 被演成空态 ⇒ 审批被静默跳过)
 *   ② 批之前: 动作**真的没执行**(业务系统里一张单子都没有)
 *   ③ 拒绝: 动作落 REJECTED, 任务收敛到「已取消」
 *   ④ 自审批被拦, 且**不消耗额度**(别人还得能批)
 *   ⑤ 刷新持久性: 待办不是只活在内存里
 *
 * ⭐⭐ 断言纪律:
 *   · **效果层优先** —— **IT 工单状态文件**（包自带写工具真的写出来的东西）
 *     是"动作真的执行了"的证据; 动作账本只是账本的**声称**。
 *   · **两个独立来源交叉核对** —— 界面 + 后端 API + 业务系统文件。
 *   · **不写死业务文案** —— 断言落在"待办还在/不在"、"状态是 X"、
 *     "单子多了几张"这类**效果**上, 不落在 antd 的中文措辞上。
 *   · 用例之间**零共享状态** —— 每条自己造夹具, 不复用上一条留下的数据。
 *
 * ⚠️⚠️ **2026-12-08 切片 4 收尾：本文件已转正（describe.skip 摘掉）**。
 *   切片 2 · 2e-3 曾把这份文件停用, 理由是「两条腿都退场了」:
 *     ① 效果层证据源（演示财务 MCP server 的状态文件）已删;
 *     ② 夹具要的「EXTERNAL 档动作」没有对象（当前包只有 READ 档工具）。
 *   ⇒ 切片 3 给 IT 包加了**包自带写工具**（`it_ticketing`, EXTERNAL 档）
 *     ⇒ 两条腿都回来了: 证据源 = **IT 工单状态文件**,
 *       夹具 = 派一个 `it_support` 的任务让假 LLM 调工单工具。
 *   ⇒ 切片 4 · 4-11 把**完整栈**跑通了 ⇒ 「本机没跑过完整栈」这个跳过理由
 *     **失效** ⇒ 转正, 并在完整栈下**实跑**过。
 *
 * ⭐ 转正时抓到并修掉的**两个真问题**（都不是产品缺陷, 但都会让这条回归失真）:
 *   ① **夹具用错 token**: `GET /api/approvals` 要 `action:approve` 权限
 *      ⇒ **只有审批人**能列; 夹具却拿**发起人**（editor）的 token 去列
 *      ⇒ 403 ⇒ 症状极像"审批单没出现"。
 *      ⇒ 处置: 建任务/跑任务仍用发起人 token, **读待批列表**改用审批人 token
 *        （这两件事本来就不该是同一个角色）。
 *   ② ⭐⭐ **「多步 ⇒ 多条审批」**（与 4-11 的根因 D 同族）:
 *      harness 的计划有**两步**（假 LLM 的计划: 查清现状 + 给出结论）,
 *      每一步都会命中工单剧本 ⇒ **每个任务产生 2 条 EXTERNAL 动作 ⇒ 2 条审批单**,
 *      而它们的**任务标题一模一样**。
 *      ⇒ 「按标题找那一行, 断言它消失」**必然不成立**（批掉 #1, #2 又冒出来）。
 *      ⇒ 处置: 判据落在**审批单号 `#N`** 上, 并**逐条批**到
 *        「这个标题下没有待批单了」为止（与 `taskflow.spec.ts` 同款判据）。
 */

import { test, expect, type APIRequestContext, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { loginAs, createUser, freshContext, makeEditor } from './roles'
import { adminToken, apiGet, apiLogin, apiPostWithToken } from './api'
import {
  createPendingApproval,
  pendingApprovalIds,
  readItTickets,
  taskActions,
  type ApprovalRow,
} from './approvalFixtures'

test.use({ storageState: AUTH_STATE_PATH })

/**
 * ⭐ 每条用例的运行时间都花在"真的跑一遍任务"上(本机降级档几十秒),
 *   所以整组的超时给到 10 分钟 —— 单条超时应当覆盖真实成本,
 *   而不是把"慢"报成"失败"。
 */
test.describe.configure({ timeout: 600_000 })

/** 标题每次运行唯一 —— 用例之间绝不靠"上一条留下的数据"。 */
function probeTitle(kind: string): string {
  return `E2E 审批探针（${kind}）${Date.now()}-${Math.floor(Math.random() * 10000)}`
}

/** 让 admin 的页面挂上应用外壳(造用户要用页内 fetch, 需要同源上下文)。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/**
 * ⭐⭐ `makeEditor` 住在 **roles.ts**(与 createUser / freshContext 同居)——
 *   理由见那里: 这段逻辑只该有一份, 各 spec 各抄一份就是第二真相源。
 *   (2026-11-01 批次 8-X: taskActionScope.spec.ts 抄了另一个**版本** ——
 *    用 admin 建任务 ⇒ 留下一条永远批不掉的待批单 ⇒ 污染了 taskflow 的断言。)
 */

/** 关掉"干净"的浏览器上下文 —— 不能无限等(见 taskflow 的教训)。 */
async function closeQuietly(ctx: { close: () => Promise<void> }): Promise<void> {
  await Promise.race([
    ctx.close().catch(() => undefined),
    new Promise((r) => setTimeout(r, 5_000)),
  ])
}

/**
 * ⭐⭐ 把这条任务**所有**待批单逐条批掉（走界面），返回批掉了几条。
 *
 * 为什么必须循环（2026-12-08 转正时实测）:
 *   harness 的计划有**两步**（假 LLM 的计划: 查清现状 + 给出结论）,
 *   每一步都会命中工单剧本 ⇒ **每个任务产生 2 条 EXTERNAL 动作 ⇒ 2 条审批单**,
 *   而它们的**任务标题一模一样**。
 *   ⇒ 「批一条 ⇒ 那一行消失」**不成立**（批掉 #1, #2 又冒出来）。
 *   ⇒ 必须批到「这个标题下**没有待批单**了」为止。
 *
 * ⭐ 判据落在**审批单号 `#N`** 上, 不靠"第一条/最后一条"这种位置假设。
 * ⭐ 「还剩几条待批」用**接口**数（界面行数在列表刷新那一瞬可能是空的
 *   ⇒ 拿它当循环条件会**随机早退**）—— 与 `taskflow.spec.ts` 同款判据。
 */
async function approveAllPending(
  page: Page,
  request: APIRequestContext,
  title: string,
): Promise<number[]> {
  const approved: number[] = []
  for (let round = 0; round < 5; round++) {
    const ids = await pendingApprovalIds(request, title)
    if (ids.length === 0) break
    const id = ids[0]
    const row = page.getByRole('row').filter({ hasText: title }).filter({ hasText: `#${id}` })
    await expect(row, `审批中心没有待批单 #${id}`).toBeVisible({ timeout: 30_000 })
    await row.getByRole('button', { name: '批准' }).click()
    await expect(
      page.getByText(`#${id}`, { exact: true }),
      `批准之后审批单 #${id} 还在 —— 审批中心没刷新, 用户会以为没批成功而重复批`,
    ).toHaveCount(0, { timeout: 60_000 })
    approved.push(id)
  }
  expect(
    await pendingApprovalIds(request, title),
    '所有待批单都批完了, 这条任务却还挂在审批中心',
  ).toHaveLength(0)
  return approved
}

/**
 * ⭐⭐ 本文件造出来的待审批单 —— 收尾时统一拒掉。
 *
 * 为什么不留着: 一条**永远批不掉**的待办会一直挂在审批中心里, 于是
 * "审批中心是空的"那类断言全部变红 —— 而症状是"另一个用例红了",
 * 与真正的病因(这里留了张单子)隔了三层, 极难定位。
 *
 * ⚠️ 但**自审批那条除外**: 它的发起人就是 admin, 而自审批连**拒绝**都拦
 *   ⇒ admin 自己批不掉它 ⇒ 那条单子只能由**另一个 admin** 清掉
 *   (见自审批用例里的 finally)。
 */
const createdApprovalIds: number[] = []

/**
 * ⭐⭐ 本文件造出来的**任务标题** —— 收尾时用来**扫掉所有**残留待批单。
 *
 * 为什么不能只按 id 清（2026-12-08 转正时实测）:
 *   多步 harness ⇒ 一个任务可能先后产生**多条**待批单（#1、#2 …），
 *   而用例只记住了**第一条**的 id ⇒ 只清它会留下残留 ⇒
 *   那条残留会一直挂在审批中心里 ⇒ 把后面所有"审批中心是空的"类断言污染掉
 *   （症状是"另一个用例红了"，真因隔了三层）。
 */
const createdApprovalTitles: string[] = []

test.afterEach(async ({ request }) => {
  for (const id of createdApprovalIds.splice(0)) {
    await apiPostWithToken(
      request,
      `/api/approvals/${id}`,
      adminToken(),
      { approve: false, note: 'E2E 收尾清理' },
    ).catch(() => undefined)
  }
  // ⭐ 按**任务标题**扫一遍: 这个任务名下还挂着多少条待批单, 就清多少条。
  //   （清不掉的那条 —— 自审批 —— 由自审批用例自己用另一个身份清。）
  for (const title of createdApprovalTitles.splice(0)) {
    const ids = await pendingApprovalIds(request, title).catch(() => [] as number[])
    for (const id of ids) {
      await apiPostWithToken(
        request,
        `/api/approvals/${id}`,
        adminToken(),
        { approve: false, note: 'E2E 收尾清理(按标题扫)' },
      ).catch(() => undefined)
    }
  }
})

test.describe('审批中心的权限边界（浏览器级）', () => {
  test('⭐ editor 打开审批中心: 说的是「你没有审批权限」, 不是「没有待办」', async ({
    page,
    browser,
    request,
  }) => {
    await openApp(page)
    const editorName = `e2e_editor_${Date.now()}_${Math.floor(Math.random() * 10000)}`
    const editorPassword = await createUser(page, editorName, 'role_editor')

    const baseURL = test.info().project.use.baseURL
    const { ctx, page: editor } = await freshContext(browser, baseURL)
    try {
      await loginAs(editor, editorName, editorPassword)
      await gotoView(editor, 'approvals')
      await expect(editor.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 30_000 })

      // ⭐ 界面必须说清"你没权限"
      await expect(
        editor.getByTestId('approvals-forbidden'),
        'editor 打开审批中心没有看到「你没有审批权限」—— 403 被当成"没有待办"了',
      ).toBeVisible({ timeout: 30_000 })

      // ⭐⭐ 核心断言: 那句空态**不能**出现。
      //   它才是把"我没权限看"演成"没有待批的东西"的那句话 ——
      //   用户看到它会以为不需要批任何东西, 于是审批被静默跳过。
      await expect(editor.getByText('当前没有待审批的动作')).toHaveCount(0)
    } finally {
      await closeQuietly(ctx)
    }

    // ── 第二个独立来源: 后端确实回 403 ────────────────────────────
    // (不是前端自己编的"无权"文案)
    const token = await apiLogin(request, editorName, editorPassword)
    const res = await request.get('/api/approvals?status_filter=pending', {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(res.status(), 'editor 调 /api/approvals 应当 403(action:approve 只有 admin)').toBe(403)
  })
})

test.describe('审批的动作后果（浏览器级）', () => {
  test('⭐ 批之前: 动作停在待审批, IT 工单系统里**一张单子都没有**; 批完才有', async ({
    page,
    request,
  }) => {
    await openApp(page)
    const editor = await makeEditor(request, page)

    // 业务系统的**基线**(跨运行共享 ⇒ 只看增量)
    const baseline = Object.keys(readItTickets()).length

    const fx = await createPendingApproval(request, {
      token: editor.token,
      title: probeTitle('批前未执行'),
    })
    createdApprovalIds.push(fx.approvalId)
    createdApprovalTitles.push(fx.title)

    // ── 效果层: 任务跑完了, 但财务系统里**没有新单子** ──────────
    // ⭐ 这是"动作真的没执行"的**最强**证据: 账本说 PENDING_APPROVAL
    //   只是账本的声称; 财务系统里那张单子才是"真的执行了"。
    const afterRun = Object.keys(readItTickets()).length
    expect(
      afterRun,
      '任务停在风险闸上, IT 工单系统却已经有单子 —— 动作在审批前就执行了, 审批形同虚设',
    ).toBe(baseline)

    // ── 账本层: 那行停在待审批, 从没执行过, 也没有审批人 ─────────
    const actions = await taskActions(request, fx.taskId)
    const row = actions.find((a) => a.id === fx.actionId)
    expect(row, '动作账本里没有这条动作').toBeTruthy()
    expect(row!.status).toBe('PENDING_APPROVAL')
    expect(row!.executed_at).toBeNull()
    expect(row!.approved_by).toBeNull()

    // ── 界面层: 审批中心里这条待办在 ──────────────────────────────
    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    const approvalRow = page.getByRole('row').filter({ hasText: fx.title })
    await expect(
      approvalRow,
      '审批中心没有这条待办 —— 审批单没被自动创建, 或者列表没刷新',
    ).toBeVisible({ timeout: 30_000 })

    // ── 批它(们) ─────────────────────────────────────────────────
    // ⭐⭐ 多步 harness ⇒ 同一个任务标题下可能有多条待批单（#1、#2 …），
    //   批掉一条下一条又冒出来 ⇒ 必须**逐条批**到没有为止。
    //   判据落在**审批单号**上, 不靠"第一条/最后一条"这种位置假设。
    const approved = await approveAllPending(page, request, fx.title)
    expect(approved.length, '一条待批单都没批到 —— 这条用例没测到东西').toBeGreaterThan(0)

    // ── 效果层: 现在 IT 工单系统里**多了一张单子** ───────────────────
    // ⭐ 每批准一条 EXTERNAL 动作 ⇒ 工具真的写出一张工单 ⇒ 增量应当
    //   **等于**批掉的条数（不是"至少一张" —— 那太松, 抓不到多写/少写）。
    await expect
      .poll(() => Object.keys(readItTickets()).length, {
        timeout: 60_000,
        message: '批准后 IT 工单系统里始终没有出现工单 —— 审批通过没有驱动执行',
      })
      .toBe(baseline + approved.length)
  })

  test('⭐ 拒绝: 动作落 REJECTED, 任务收敛到「已取消」', async ({ page, request }) => {
    await openApp(page)
    const editor = await makeEditor(request, page)

    const baseline = Object.keys(readItTickets()).length
    const fx = await createPendingApproval(request, {
      token: editor.token,
      title: probeTitle('拒绝'),
    })
    createdApprovalIds.push(fx.approvalId)
    createdApprovalTitles.push(fx.title)

    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    const approvalRow = page.getByRole('row').filter({ hasText: fx.title })
    await expect(approvalRow, '审批中心没有这条待办').toBeVisible({ timeout: 30_000 })

    await approvalRow.getByRole('button', { name: '拒绝' }).click()
    // ⭐ 按**自己那条**判定消失(不按全局空态) —— 见上面那条用例的注释。
    await expect(
      page.getByRole('row').filter({ hasText: fx.title }),
      '拒绝之后这条待办还在 —— 审批中心没刷新',
    ).toHaveCount(0, { timeout: 60_000 })

    // ── 账本层: 动作落 REJECTED ──────────────────────────────────
    const actions = await taskActions(request, fx.taskId)
    const row = actions.find((a) => a.id === fx.actionId)
    expect(row, '动作账本里没有这条动作').toBeTruthy()
    expect(row!.status).toBe('REJECTED')
    expect(row!.executed_at, '被拒的动作不该有执行时间').toBeNull()

    // ── 任务层: WAITING_APPROVAL → CANCELLED ─────────────────────
    const task = await apiGet<{ status: string }>(request, `/api/tasks/${fx.taskId}`)
    expect(task.status, '拒绝之后任务没有收敛到 CANCELLED').toBe('CANCELLED')

    // ── 效果层: 被拒的动作**真的没执行** ──────────────────────────
    expect(
      Object.keys(readItTickets()).length,
      '动作被拒了, IT 工单系统里却有单子 —— 拒绝没拦住执行',
    ).toBe(baseline)

    // ── 界面层: 任务台显示「已取消」 ─────────────────────────────
    await gotoView(page, 'tasks')
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
    const taskRow = page.getByRole('row').filter({ hasText: fx.title })
    await expect(taskRow, '任务台里看不到这条任务').toBeVisible({ timeout: 30_000 })
    await expect(taskRow).toContainText('已取消', { timeout: 30_000 })
  })

  test('⭐ 自审批被拦: 界面不报成功, 审批单**没被消耗**(别人还得能批)', async ({
    page,
    request,
  }) => {
    await openApp(page)

    // ⭐⭐ 造**第二个 admin** —— 理由是清理:
    //   自审批那条单子的发起人就是 admin 自己, 而自审批连**拒绝**都拦
    //   ⇒ admin 自己永远处理不掉它 ⇒ 它会**永远**挂在审批中心里,
    //   把后面所有"审批中心是空的"断言全部污染。
    //   换个身份来批它, 既清理干净, 又顺便证明"拦的是身份, 不是角色"。
    const admin2Name = `e2e_admin2_${Date.now()}_${Math.floor(Math.random() * 10000)}`
    const admin2Password = await createUser(page, admin2Name, 'role_admin')
    const admin2Token = await apiLogin(request, admin2Name, admin2Password)

    // ⭐ 发起人就是 admin 自己 ⇒ admin 批它 = 自审批
    //   (requested_by = 任务发起人, app/tasks/runner.py:235)
    const fx = await createPendingApproval(request, {
      token: adminToken(),
      title: probeTitle('自审批'),
    })
    createdApprovalIds.push(fx.approvalId)
    createdApprovalTitles.push(fx.title)

    try {
      await gotoView(page, 'approvals')
      await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
      const approvalRow = page.getByRole('row').filter({ hasText: fx.title })
      await expect(approvalRow, '审批中心没有这条待办').toBeVisible({ timeout: 30_000 })

      await approvalRow.getByRole('button', { name: '批准' }).click()

      // ⭐ 界面必须报错 —— 先等**某个**提示出现, 再断言成功提示没出现。
      //   (直接断言"成功提示不存在"会在提示还没出现时就通过 ⇒ 假绿。)
      await expect(
        page.locator('.ant-message-notice-content').first(),
        '点批准之后界面一个提示都没有 —— 用户不知道发生了什么',
      ).toBeVisible({ timeout: 20_000 })
      await expect(
        page.getByText('已批准, 任务将自动继续执行'),
        '自审批被拒了, 界面却报「已批准」—— 后端 403 被演成了成功',
      ).toHaveCount(0)

      // ── 决定性判据: 审批单**仍在** pending, 且没有审批人 ──────────
      // ⭐ 这条比界面文案更硬: 自审批被拦时**不消耗额度**
      //   (app/api/tasks.py::decide_approval 的注释写明了这一点) ——
      //   若改成 rejected, 攻击者就能把一个本该被真人批准的动作永久卡死。
      const body = await apiGet<{ approvals: ApprovalRow[]; total: number }>(
        request,
        '/api/approvals?status_filter=pending',
      )
      const still = body.approvals.find((r) => r.id === fx.approvalId)
      expect(still, '自审批被拒后审批单不该消失 —— 别人还得能正常批它').toBeTruthy()
      expect(still!.status).toBe('pending')
      expect(still!.decided_by).toBeNull()

      // 界面上那条待办也还在
      await expect(approvalRow, '自审批被拒后待办不该从界面上消失').toBeVisible({ timeout: 10_000 })
    } finally {
      // ⭐ 用**另一个** admin 拒掉它 —— admin 自己批不掉这条(自审批),
      //   留着它会污染后面所有"审批中心是空的"断言。
      await apiPostWithToken(
        request,
        `/api/approvals/${fx.approvalId}`,
        admin2Token,
        { approve: false, note: 'E2E 收尾清理(换身份)' },
      ).catch(() => undefined)
    }
  })

  test('⭐ 刷新持久性: 待办刷新后还在; 批完刷新后确实没了', async ({ page, request }) => {
    await openApp(page)
    const editor = await makeEditor(request, page)

    const fx = await createPendingApproval(request, {
      token: editor.token,
      title: probeTitle('刷新持久性'),
    })
    createdApprovalIds.push(fx.approvalId)
    createdApprovalTitles.push(fx.title)

    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    const approvalRow = page.getByRole('row').filter({ hasText: fx.title })
    await expect(approvalRow, '审批中心没有这条待办').toBeVisible({ timeout: 30_000 })

    // ── 刷新 ─────────────────────────────────────────────────────
    // ⚠️ 刷新后视图会回到默认画布(导航状态没落盘), 所以要重新导航一次 ——
    //   **这恰恰是这条用例的意义**: 重新导航 = 重新拉数据,
    //   数据来自后端而不是内存里的那份。
    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    await expect(
      page.getByRole('row').filter({ hasText: fx.title }),
      '刷新后待办没了 —— 待办只活在内存里, 换个页面就消失',
    ).toBeVisible({ timeout: 30_000 })

    // ── 批掉(可能有多条), 再刷新 ─────────────────────────────────
    // ⭐ 多步 ⇒ 同一个标题下可能有多条待批单 ⇒ 逐条批到没有为止。
    await approveAllPending(page, request, fx.title)
    await expect(
      page.getByRole('row').filter({ hasText: fx.title }),
      '批准之后这条待办还在 —— 审批中心没刷新',
    ).toHaveCount(0, { timeout: 60_000 })

    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    await expect(
      page.getByRole('row').filter({ hasText: fx.title }),
      '批完之后刷新, 待办又回来了 —— 审批单的状态没落库',
    ).toHaveCount(0)
  })
})
