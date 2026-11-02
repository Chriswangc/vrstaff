/**
 * ============================================================
 * actionBusAudit.spec.ts — ActionBus 审计流水页签（浏览器级）
 * ============================================================
 *
 * 缺陷背景 (2026-10-31 批次 8-Q):
 *
 *   这个页签是 ActionBus 的**唯一对外审计面**（backend/app/actions/bus.py
 *   是所有副作用的唯一收口点），但浏览器层对它只有一条断言：
 *
 *     const emptyHint = page.getByText(/还没有任务/)
 *     const table = page.locator('.ant-table')
 *     await expect(emptyHint.or(table).first()).toBeVisible()
 *
 *   ⭐⭐ 这条断言在**两种形态下都通过** —— 空态出现时通过，表格出现时
 *   也通过 ⇒ 它的检出能力是**零**。而且它只说"有东西出现了"，
 *   根本没说那东西**对不对**：
 *     · 风险档 / 结局两列是不是同一个口径？（8-N 修过一次，8-Q 发现
 *       编排页那一处状态迁移仍是裸英文枚举 ⇒ G-44）
 *     · 幂等键会不会把整条 sha256 摊开把表格撑爆？
 *     · 高风险行到底有没有高亮？
 *     · 待审批的动作到底有没有「去审批」入口？点了能不能到审批中心？
 *
 * 8-Q 的判据升级（见 backend/tests/render_points.py）:
 *   「清单 ≠ 覆盖」—— 光说"这个组件被某个测试 import 过"抓不到
 *   G-44（它既在清单里、又被 import 过）。所以浏览器层也改成
 *   **效果级**: 渲染出来之后，看界面上**到底写了什么**。
 *
 * ⚠️ 为什么用**路由拦截**而不是"等后端造出这条数据":
 *   · 完整链路（建任务 → 运行 → 等审批 → 批准 → 重放）已由
 *     taskflow.spec.ts 走**真链路**覆盖（约 300 秒，且依赖检索降级档）。
 *   · 这里要验的是**面板的渲染**：列、口径、截断、高亮、入口。
 *     那些依赖"恰好有一条 EXTERNAL + PENDING_APPROVAL 的动作"，
 *     用真数据要等一整轮跑图 ⇒ 慢且不确定。
 *   ⇒ 拦截的只是**载荷**；页面是**真浏览器**，组件是**真组件**，
 *     antd 的表格/标签/省略号都是真的。
 *
 * ⭐ 断言纪律:
 *   · **文案不写死** —— 风险档/结局/状态一律 import 前端标签表
 *     (stores/workforce.ts)，那是唯一真相源。写死「外部副作用」的
 *     话，措辞一改这条用例就假红（8-N 已经吃过一次）。
 *   · **不许有空跑** —— 断言前先证明目标元素**真的渲染出来了**。
 *   · **不许有恒真断言** —— 「两个相等的两边」会让跨源核对恒真；
 *     这里全部改成"界面上不许出现裸英文枚举"这种**否定式**判据。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
// ⭐ 文案真相源在前端（stores/workforce.ts）。这里 import 它而不是写死措辞 ——
//   写死的话，改一次文案这条用例就假红（8-N 的教训）。
//   （e2e 里 import 前端模块是既成做法：taskflow.spec.ts 就 import 了 ACTION_LABELS。）
import { RISK_LABELS, ACTION_LABELS, STATUS_LABELS } from '../src/stores/workforce'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 120_000 })

/** 让 admin 的页面挂上应用外壳。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/** 探针用的任务 id。故意不是真实 uuid —— 一眼能看出是测试数据。 */
const PROBE_TASK_ID = 'zzq_audit_probe_task'

/** 探针动作的 id（决定 `audit-approve-<id>` 这个 testid）。 */
const PROBE_ACTION_ID = 41

/**
 * ⭐ 一条**不可能是写死值**的幂等键。
 *
 * 为什么要长: 界面把幂等键截断到 18 字符 —— 键短的话，"整条摊开"和
 * "截断"看起来一模一样 ⇒ 断言恒真。够长才能分辨。
 */
const PROBE_IDEMPOTENCY_KEY =
  'sha256:6f1d0c9a4b7e2d8f3a5c1e9b0d7f4a2c8e5b3d1f9a7c4e2b8d6f0a3c7e1b5d9'

/** 探针时间戳。界面渲染成 `2026-10-31 08:15:00`（把 T 换成空格）。 */
const PROBE_CREATED_AT = '2026-10-31T08:15:00'

/** 探针任务（非终态 ⇒ 面板会自动选中它）。 */
const PROBE_TASK = {
  task_id: PROBE_TASK_ID,
  title: '探针任务：动作账本渲染口径',
  goal: '验证审计流水页签把同一份动作账本渲染成同一个口径',
  acceptance_criteria: '表格里看不到任何裸英文枚举',
  employee_id: 'finance_employee',
  source: 'manual',
  created_by: 'admin',
  parent_task_id: null,
  status: 'WAITING_APPROVAL',
  plan_json: '',
  result_json: '',
  conversation_id: null,
  created_at: PROBE_CREATED_AT,
  updated_at: PROBE_CREATED_AT,
  finished_at: null,
}

/**
 * ⭐ 探针动作：**外部副作用 + 待审批**。
 *
 * 这两个值是刻意挑的:
 *   · EXTERNAL ⇒ 触发高风险行高亮（`audit-row-highrisk`）
 *   · PENDING_APPROVAL ⇒ 触发「去审批」入口 + 待审批计数徽标
 */
const PROBE_ACTION = {
  id: PROBE_ACTION_ID,
  task_id: PROBE_TASK_ID,
  step_index: 7,
  server_id: 'ext_finance',
  tool_name: 'create_reimbursement',
  args_json: '{"amount": 899}',
  risk_level: 'EXTERNAL',
  status: 'PENDING_APPROVAL',
  idempotency_key: PROBE_IDEMPOTENCY_KEY,
  result_json: '',
  error: null,
  approved_by: null,
  approved_by_name: null,
  approved_at: null,
  created_at: PROBE_CREATED_AT,
  executed_at: null,
}

/** 探针事件：一次状态迁移（PLANNED → EXECUTING）。 */
const PROBE_EVENT = {
  id: 1,
  task_id: PROBE_TASK_ID,
  from_status: 'PLANNED',
  to_status: 'EXECUTING',
  actor: 'system',
  actor_name: '系统',
  reason: '开始执行',
  created_at: '2026-10-31T08:15:03',
}

/**
 * ⭐ 把任务域的三个端点**整个**换掉。
 *
 * ⚠️ 为什么不是 `route.fetch()` + 改几个字段:
 *   隔离库是空的 ⇒ 面板会停在空态，**根本不会去请求动作账本** ⇒
 *   后面那些断言全部空跑。要让动作账本被加载，必须**有一个任务**，
 *   而这个任务的形态（EXTERNAL + PENDING_APPROVAL）不该由测试去建。
 *   ⇒ 这里直接喂一整份探针数据。
 *
 * ⭐⭐⭐ 为什么用 **URL 判定函数**而不是 glob:
 *   一条 "api/tasks" 前缀的 glob 会把 vite 提供的**源码模块**
 *   `http://localhost:13211/src/api/tasks.ts` **一起匹配上**
 *   —— 两者同形(都含 "api/tasks")! ⇒ 那个模块请求被 fulfill 成 JSON,
 *   前端的模块图当场断掉, **整个应用外壳都挂不上**
 *   (症状: `module-rail` 永远不出现, 而且 4 条用例全在第一步就红,
 *   看起来像"登录态坏了", 真因却在拦截规则)。
 *   ⇒ 只按 **pathname** 判定: 必须是 `/api/tasks` 或 `/api/tasks/...`。
 *   (这与 promiseHonesty.spec.ts 用的 employees 通配侥幸没撞上同形
 *    源码文件有关 —— `src/api/` 下没有 employees.ts。别把运气当纪律。)
 */
async function stubTaskDomain(
  page: Page,
  payload: { tasks: unknown[]; actions: unknown[]; events: unknown[] },
): Promise<void> {
  await page.route(
    (url) => url.pathname === '/api/tasks' || url.pathname.startsWith('/api/tasks/'),
    async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path.endsWith('/actions')) {
        await route.fulfill({ json: payload.actions })
        return
      }
      if (path.endsWith('/events')) {
        await route.fulfill({ json: payload.events })
        return
      }
      await route.fulfill({
        json: {
          tasks: payload.tasks,
          total: payload.tasks.length,
          active_total: payload.tasks.length,
        },
      })
    },
  )
}

/** 打开编排页的「ActionBus 审计流水」页签。 */
async function openAuditTab(page: Page): Promise<void> {
  await gotoView(page, 'orchestration')
  await page.getByText('ActionBus 审计流水', { exact: true }).click()
}

test.describe('ActionBus 审计流水页签（浏览器级）', () => {
  test('⭐⭐⭐ 动作账本: 6 列齐全, 风险档与结局是同一个口径(中文, 不是裸英文枚举)', async ({
    page,
  }) => {
    await stubTaskDomain(page, {
      tasks: [PROBE_TASK],
      actions: [PROBE_ACTION],
      events: [PROBE_EVENT],
    })
    await openApp(page)
    await openAuditTab(page)

    // ⭐ 先证明面板真的渲染出来了 —— 否则后面的断言全在空跑。
    //   (这个页签历史上只有一条"有东西出现了"的二选一断言。)
    //   ⚠️ 这里断言"恰好一张表": 审计流水页签的契约就是"一块动作账本表格",
    //   多一张说明布局改了 —— 那时这条断言会**指名道姓**地告诉你,
    //   而不是让后面那些定位器悄悄指到另一张表上。
    const tables = page.locator('.ant-table')
    await expect(tables, '审计流水页签没有渲染出动作账本表格').toHaveCount(1, { timeout: 30_000 })

    // ── 6 个有名字的表头 ────────────────────────────────────────────
    const headers = (await tables.locator('thead th').allInnerTexts()).map((t) => t.trim())
    for (const title of ['#', '工具', '风险档', '结局', '时间']) {
      expect(headers, `动作账本缺表头「${title}」⇒ 实际表头 = ${JSON.stringify(headers)}`).toContain(
        title,
      )
    }
    expect(
      headers.some((h) => h.includes('幂等键')),
      `动作账本缺「幂等键」列 ⇒ 实际表头 = ${JSON.stringify(headers)}`,
    ).toBe(true)

    // ── 那一行 ──────────────────────────────────────────────────────
    const row = page.locator('tr.ant-table-row').filter({ hasText: 'create_reimbursement' })
    await expect(row, '动作账本里没有那条外部副作用动作').toHaveCount(1, { timeout: 30_000 })
    // ⭐ 后端下发的字段确实被渲染出来了（表不是空的、也不是写死的）
    // ⭐⭐ 8-W: 改成会重试的断言(行内容是异步渲染的)
    await expect(row, '工具列没渲染后端下发的工具名').toContainText('create_reimbursement', {
      timeout: 20_000,
    })
    await expect(row, '工具列没渲染后端下发的 server_id').toContainText('ext_finance', {
      timeout: 20_000,
    })
    await expect(row, '时间列没渲染后端下发的时间戳').toContainText('2026-10-31 08:15:00', {
      timeout: 20_000,
    })

    // ⭐⭐ 口径: 风险档与结局**都**必须是中文, 都不许摊裸英文枚举。
    //   这一对是 8-N 修过一次、8-Q 又发现编排页漏掉一处的同族缺陷 ——
    //   同一张表里两列两个口径。
    // ⭐⭐ 8-W: 全部改成**会重试**的断言, 且**先肯定后否定** ——
    //   否定式放在前面会在文本还没渲染时**空跑通过**。
    await expect(row, '风险档不是中文').toContainText(RISK_LABELS.EXTERNAL.text, {
      timeout: 20_000,
    })
    await expect(row, '风险档摊出了裸英文枚举 EXTERNAL').not.toContainText('EXTERNAL', {
      timeout: 20_000,
    })
    await expect(row, '结局不是中文').toContainText(ACTION_LABELS.PENDING_APPROVAL, {
      timeout: 20_000,
    })
    await expect(row, '结局摊出了裸英文枚举 PENDING_APPROVAL').not.toContainText(
      'PENDING_APPROVAL',
      { timeout: 20_000 },
    )

    // ⭐ 高风险行必须高亮（EXTERNAL/DESTRUCTIVE ⇒ 左侧风险色条）
    await expect(row, 'EXTERNAL 动作没有加高风险行高亮').toHaveClass(/audit-row-highrisk/)

    // ⭐ 幂等键: 截断 + 带省略标记, 但**必须来自后端**（前缀对得上）
    const keyCell = row.locator('td').filter({ hasText: PROBE_IDEMPOTENCY_KEY.slice(0, 18) })
    await expect(keyCell, '幂等键列没渲染出后端下发的幂等键').toHaveCount(1)
    // ⭐⭐ 8-W: 先用会重试的断言等它真的有内容, 再读长度 ——
    //   否则会在内容还没渲染时读到空串, 长度断言就成了空跑。
    await expect(keyCell, '幂等键截断后没有省略标记').toContainText('…', { timeout: 20_000 })
    const keyText = (await keyCell.innerText()) || '' // e2e-allow: 取长度用的快照(上面已用会重试的断言等它有内容)
    expect(keyText, '幂等键被整条摊开了 ⇒ 表格会被撑爆').not.toContain(PROBE_IDEMPOTENCY_KEY)
    expect(keyText.length, `幂等键列摊得过长（${keyText.length} 字符）`).toBeLessThanOrEqual(24)

    // ⭐ 待审批计数徽标: 待审批的动作有几条就该写几。
    //   ⚠️ 徽标在**面板头**(不在行里) —— 结局列那个「待审批」是**另一个**标签,
    //   它后面没有数字 ⇒ 用「待审批 1」这个带数字的整串去定位, 两者不会混。
    await expect(
      page.getByText('待审批 1'),
      '待审批计数徽标没出现或数目不对 ⇒ 面板头没把待批数说出来',
    ).toBeVisible({ timeout: 20_000 })
  })

  test('⭐⭐ 事件流水里的状态迁移是中文(8-Q G-44 的浏览器级兜底)', async ({ page }) => {
    await stubTaskDomain(page, {
      tasks: [PROBE_TASK],
      actions: [PROBE_ACTION],
      events: [PROBE_EVENT],
    })
    await openApp(page)
    await openAuditTab(page)

    // ⭐ 事件流水在右边的 CodePane 里（标题 task_events · append-only）
    const pane = page.getByTestId('code-pane').filter({ hasText: 'task_events' })
    await expect(pane, '事件流水面板没渲染出来').toHaveCount(1)
    // ⭐⭐ G-44 的核心: 状态迁移不许摊裸英文枚举。
    //   缺陷现场是 `PLANNED → RUNNING` 这种原文插值。
    // ⭐⭐ 8-W: 改成会重试的断言(事件流水是异步拉回来才渲染的)
    await expect(pane, '事件流水里摊出了裸英文枚举 PLANNED').not.toContainText('PLANNED', {
      timeout: 20_000,
    })
    await expect(pane, '事件流水里摊出了裸英文枚举 EXECUTING').not.toContainText('EXECUTING', {
      timeout: 20_000,
    })
    await expect(
      pane,
      '事件流水里没有中文的状态迁移 ⇒ 状态没走标签表',
    ).toContainText(`${STATUS_LABELS.PLANNED} → ${STATUS_LABELS.EXECUTING}`, { timeout: 20_000 })
  })

  test('⭐⭐ 「去审批」入口点下去真的能到审批中心', async ({ page }) => {
    await stubTaskDomain(page, {
      tasks: [PROBE_TASK],
      actions: [PROBE_ACTION],
      events: [PROBE_EVENT],
    })
    await openApp(page)
    await openAuditTab(page)

    const approve = page.getByTestId(`audit-approve-${PROBE_ACTION_ID}`)
    await expect(approve, '待审批动作没有「去审批」入口').toBeVisible({ timeout: 20_000 })
    await expect(approve, '「去审批」入口没有说明它是去审批的').toContainText('去审批')

    await approve.click()
    // 审批中心 = 虚拟员工模块的画布（WorkforceView initialTab='approvals'）
    await expect(
      page.getByRole('tab', { name: /审批中心/ }),
      '点了「去审批」却没落到审批中心 ⇒ 按钮在许诺一件做不到的事',
    ).toBeVisible({ timeout: 20_000 })
  })

  test('⭐ 空库时给出明确空态(不是表格, 也不是白屏)', async ({ page }) => {
    await stubTaskDomain(page, { tasks: [], actions: [], events: [] })
    await openApp(page)
    await openAuditTab(page)

    await expect(
      page.getByText(/还没有任务/),
      '空库时没有给出明确空态 ⇒ 用户只看到一片白',
    ).toBeVisible({ timeout: 30_000 })
    // ⭐ 空态下不该有表格（渲染了表格就意味着它在拿"没有数据"当"有数据"讲）
    await expect(page.locator('.ant-table'), '空库时却渲染出了动作账本表格').toBeHidden()
  })
})
