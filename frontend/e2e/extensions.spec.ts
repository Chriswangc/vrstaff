/**
 * ============================================================
 * extensions.spec.ts — 拓展：内置 MCP server 的可见性与启停（浏览器级）
 * ============================================================
 *
 * 拓展页是"改绑定 = 改员工能力"的入口(AGENTS.md §E): 员工↔server 的唯一真相
 * 是 extensions.config.employee_id, 页面上改一下就换能力, 零代码改动。
 * 正因为它这么有权力, 它的**可见性与启停是否真的落库**必须有人守 ——
 * "改了没生效"在这里等于"员工能力表与界面不一致"。
 *
 * ⚠️ 断言用 server 的**显示名**而不是 id: 页面渲染的是 name,
 *   而 name 是用户真正读到的标识; 用 id 断言等于测了一个用户看不见的属性。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'

test.use({ storageState: AUTH_STATE_PATH })

/** 内置 demo MCP server 的显示名, 与 extensions.py::BUILTIN_MCP_SERVERS 一致。 */
const BUILTIN_NAMES = [
  'HR 事务系统 (demo)',
  '财务系统 (demo)',
  '销售系统 (demo)',
  '运营数据系统 (demo)',
  '工作区文件 (demo)',
  '工作区 Shell (demo)',
]

async function openExtensions(page: Page): Promise<void> {
  await page.goto('/')
  await page.getByTestId('nav-extensions').click()
  await expect(page.locator('.ant-table').first()).toBeVisible({ timeout: 20_000 })
}

test.describe('拓展（浏览器级）', () => {
  test('六个内置 demo MCP server 都在列表里', async ({ page }) => {
    await openExtensions(page)
    // 后端 lifespan 会 ensure_builtin_mcp_servers() 自动注册,
    // 页面不刷新拿不到 —— 这里断言的是"启动即注册"这条契约
    for (const name of BUILTIN_NAMES) {
      await expect(page.getByText(name, { exact: false }).first()).toBeVisible({ timeout: 15_000 })
    }
  })

  test('拓展页列出名称/类型/状态/启用四列', async ({ page }) => {
    await openExtensions(page)
    for (const col of ['名称', '类型', '状态', '启用']) {
      await expect(page.getByRole('columnheader', { name: col })).toBeVisible({ timeout: 15_000 })
    }
  })

  test('风险档只藏在编辑弹窗的 JSON 里 —— 列表页看不到 DESTRUCTIVE', async ({ page }) => {
    await openExtensions(page)
    const row = page.getByRole('row').filter({ hasText: '工作区 Shell (demo)' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })

    // ⚠️ 这条用例钉住的是一个**已确认的可见性缺口**:
    //   风险档决定该 server 的每个动作要不要审批(动作总线四档分级), 但
    //   列表页没有风险列, 编辑弹窗里也没有独立字段 —— 它只是配置 JSON 文本
    //   里的一个 "risk" 值。管理员要判断"哪些源会触发审批"必须逐个点开、
    //   在一大段 JSON 里找字符串。
    //   断言写在"打开弹窗能看到 risk: DESTRUCTIVE", 将来真的给列表加了风险列,
    //   这条会红 —— 那正是应该改的地方, 而不是让它悄悄固化。
    // ⚠️ 用 aria-label 而不是 getByTitle('编辑'): 那个 title 挂在 Tooltip 上,
    //   只在悬停时进入 DOM; 按钮本身曾经**没有可访问名**(图标按钮的常见问题),
    //   已由 aria-label 补上。
    await row.getByRole('button', { name: /^编辑 / }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible({ timeout: 15_000 })

    const configBox = dialog.locator('textarea')
    await expect(configBox).toHaveValue(/DESTRUCTIVE/, { timeout: 10_000 })
    await dialog.getByRole('button', { name: '取 消' }).click()
  })

  test('⭐ 改员工↔server 绑定 = 改员工能力（名册的能力标签跟着变）', async ({ page }) => {
    await openExtensions(page)
    const row = page.getByRole('row').filter({ hasText: 'HR 事务系统 (demo)' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })

    // ⚠️ 绑定写在 config JSON 的 **employee_id** 字段里(AGENTS.md §E:
    //   "员工↔server 绑定的唯一真相 = extensions.config.employee_id")。
    //   页面给的是一整块 JSON 文本, 所以这里按 JSON 改, 不猜字符串。
    const openEditor = async () => {
      await row.getByRole('button', { name: /^编辑 / }).click()
      const dialog = page.getByRole('dialog')
      await expect(dialog).toBeVisible({ timeout: 15_000 })
      return dialog
    }

    const dialog = await openEditor()
    const box = dialog.locator('textarea')
    const original = await box.inputValue()
    const cfg = JSON.parse(original) as Record<string, unknown>
    expect(cfg.employee_id, '内置 HR server 默认绑给 hr_assistant').toBe('hr_assistant')

    // 改绑定: hr_assistant → ops
    cfg.employee_id = 'ops'
    await box.fill(JSON.stringify(cfg, null, 2))
    await dialog.getByRole('button', { name: /保\s*存/ }).click()
    await expect(dialog).toBeHidden({ timeout: 15_000 })

    // 名册: 运营专员 现在挂着这个系统, HR 助理 不再挂着
    // ⚠️ 必须**刷新页面**: 名册只在 employees 为空时才重新拉,
    //   而 store 里还留着改动前的快照 —— 不刷新就会看到"改了没生效"的假象。
    await page.reload()
    await expect(page.getByTestId('employee-card-ops')).toBeVisible({ timeout: 30_000 })
    await expect(
      page.getByTestId('employee-card-ops'),
      '改了绑定, 但运营专员的能力标签没跟着变 —— "改绑定=改能力"是句空话',
    ).toContainText('HR 事务系统 (demo)', { timeout: 20_000 })
    await expect(page.getByTestId('employee-card-hr_assistant')).not.toContainText(
      'HR 事务系统 (demo)',
    )

    // 改回去(免得影响后续用例 —— 用例之间零隐式依赖)
    await openExtensions(page)
    const dialog2 = await openEditor()
    const box2 = dialog2.locator('textarea')
    const cfg2 = JSON.parse(await box2.inputValue()) as Record<string, unknown>
    cfg2.employee_id = 'hr_assistant'
    await box2.fill(JSON.stringify(cfg2, null, 2))
    await dialog2.getByRole('button', { name: /保\s*存/ }).click()
    await expect(dialog2).toBeHidden({ timeout: 15_000 })

    await page.reload()
    await expect(page.getByTestId('employee-card-hr_assistant')).toContainText(
      'HR 事务系统 (demo)',
      { timeout: 20_000 },
    )
  })

  test('停用一个扩展源后刷新仍是停用(真的落库了)', async ({ page }) => {
    await openExtensions(page)
    const row = page.getByRole('row').filter({ hasText: '运营数据系统 (demo)' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })

    const toggle = row.locator('.ant-switch').first()
    const before = await toggle.getAttribute('class')
    const wasOn = (before ?? '').includes('ant-switch-checked')
    await toggle.click()

    // 刷新后状态必须保持 —— 否则"改了没生效", 员工能力表与界面就对不上了
    await page.reload()
    await expect(page.getByTestId('nav-extensions')).toBeVisible({ timeout: 20_000 })
    await page.getByTestId('nav-extensions').click()
    const row2 = page.getByRole('row').filter({ hasText: '运营数据系统 (demo)' }).first()
    await expect(row2).toBeVisible({ timeout: 20_000 })
    const after = (await row2.locator('.ant-switch').first().getAttribute('class')) ?? ''
    expect(after.includes('ant-switch-checked')).toBe(!wasOn)

    // 改回原状, 免得影响后续用例(隔离库, 但保持"用例之间无隐式依赖"的纪律)
    await row2.locator('.ant-switch').first().click()
    await expect
      .poll(async () =>
        ((await row2.locator('.ant-switch').first().getAttribute('class')) ?? '').includes(
          'ant-switch-checked',
        ),
      )
      .toBe(wasOn)
  })

  // ============================================================
  // ⭐⭐ 状态列不许说谎 (2026-10-20)
  // ============================================================
  //
  // 事故形态: 每一行都显示「运行中」—— 包括 WeKnora(部署里根本没开)
  // 与六个内置 demo server(从没验证过能不能通)。
  // 根因: 后端把 extensions.status 在启动期写死成 'active', 前端又是
  //   `status === 'active' ? 运行中 : 错误`。
  //
  // ⚠️ E2E 每次跑都用**全新的隔离库**(globalSetup 的 mkdtempSync),
  //   所以"从没检测过"是确定状态, 不是上一轮跑剩的残留。
  test('⭐ 从没检测过的源显示「未检测」, 绝不是「运行中」', async ({ page }) => {
    await openExtensions(page)
    const row = page.getByRole('row').filter({ hasText: '财务系统 (demo)' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })

    // 先等「未检测」出现, 再断言"不是运行中" ——
    // 反过来写的话, not.toContainText 会立刻通过(表格还没渲染), 变成空断言。
    await expect(row).toContainText('未检测', { timeout: 20_000 })
    await expect(row).not.toContainText('运行中')
  })

  test('⭐ 本部署未启用 WeKnora → 显示「未启用」而不是「运行中」', async ({ page }) => {
    await openExtensions(page)
    // E2E 后端固定 WEKNORA_ENABLED=false(globalSetup 里写死)
    const row = page.getByRole('row').filter({ hasText: 'WeKnora (内置)' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })

    await expect(row).toContainText('未启用', { timeout: 20_000 })
    await expect(row).not.toContainText('运行中')
  })

  test('⭐ 点「检测」→ 状态列变「运行中」, 抽屉列出可用工具', async ({ page }) => {
    await openExtensions(page)
    const row = page.getByRole('row').filter({ hasText: '财务系统 (demo)' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })
    await expect(row).toContainText('未检测', { timeout: 20_000 })

    await row.getByRole('button', { name: /^检测 / }).click()

    // 抽屉: 说清"到底测出了什么" —— 连通性 + 可用工具清单
    const drawer = page.locator('.ant-drawer-content')
    await expect(drawer).toBeVisible({ timeout: 30_000 })
    // ⚠️ 断言的是**内容**而不是某句固定文案:
    //   后端给的是"MCP 可达, 发现 3 个工具: ..."这种带实测信息的句子,
    //   写死"检测通过"这种字面量, 改个措辞就红, 却没验到任何东西。
    await expect(drawer).toContainText('MCP 可达', { timeout: 30_000 })
    // ⭐ 内置财务 server 的业务工具名: 出现它就证明探活真的枚举到了工具,
    //   而不是回了一句"成功"就完事。
    await expect(drawer).toContainText('submit_reimbursement', { timeout: 30_000 })

    // 关掉抽屉 → 状态列必须变成「运行中」(探活结论已落库并回读)
    await page.keyboard.press('Escape')
    await expect(drawer).toBeHidden({ timeout: 15_000 })
    await expect(row).toContainText('运行中', { timeout: 30_000 })
  })
})
