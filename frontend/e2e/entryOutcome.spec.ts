/**
 * ============================================================
 * entryOutcome.spec.ts — 「入口存在」不等于「事情会发生」
 *   （2026-10-31 批次 8-R，浏览器级）
 * ============================================================
 *
 * ⭐⭐⭐ 这个文件存在的理由是一批**结构性**的零覆盖:
 *
 *   前几批 (8-O/8-P/8-Q) 守的都是「界面上那**一句话**是不是真的」。
 *   这一批盯的是**点下去之后到底发生了什么** —— 而那一层此前
 *   在浏览器级**一条都没有**:
 *
 *   ① 工作台的「交办任务」—— e2e 全文搜不到"交办任务"四个字
 *      (workspace.spec.ts 只验三页签、计数、换人);
 *   ② 引用来源 → 跳文档抽屉 → 看到那份文档
 *      —— chat.spec.ts 的文件头注释**声称**覆盖了"引用来源可点",
 *         实际全文没有任何一条相关断言;
 *   ③ 文档原文件预览 —— documents.spec.ts 的 8 条用例里,
 *      **没有一条点开过原文**;
 *   ④ 设置区(拓展/管理)点下去**不换模块** —— 浏览器级零覆盖
 *      (只有纯函数层的 moduleDeepLink.test.ts 覆盖了)。
 *
 * ⚠️ 断言纪律:
 *   · **跨源核对** —— 界面上的数/可见性必须与后端返回的真值一致,
 *     不写死"应该是 admin"这类具体字符串;
 *   · **断言"看不见"而不是"不存在"** —— 但对于**根本不该渲染**的入口
 *     (按权限码决定要不要挂载), 用 toHaveCount(0) 是对的
 *     (与 permissions.spec.ts 同款);
 *   · 每个用例都带**失败信息**, 让人看得懂是产品坏了还是锚点漂了。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule } from './nav'
import { apiGet, apiDocuments, uploadProbeDocument, deleteProbeDocument, type ProbeDocument } from './api'
import { createRole, createUser, freshContext, loginAs } from './roles'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 240_000 })

/** 本文件专用前缀 —— 收尾互不误伤。 */
const PREFIX = 'e2e-8r-'

interface EmployeeItem {
  employee_id: string
  display_name: string
  title: string
}

/** 进虚拟员工模块, 等左栏渲染出来。 */
async function openWorkforce(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoModule(page, 'workforce')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 10_000 })
}

/** 点左栏里的某个员工 → 进他的工作台。 */
async function openEmployeeWorkspace(page: Page, employeeId: string): Promise<void> {
  await openWorkforce(page)
  const railItem = page.getByTestId(`rail-employee-${employeeId}`)
  await expect(railItem, `左栏没出现员工 ${employeeId}`).toBeVisible({ timeout: 30_000 })
  await railItem.click()
  await expect(page.getByRole('tab', { name: '对话' })).toBeVisible({ timeout: 30_000 })
}

/** 切到工作台的「任务」页签 (交办入口在那一页签里)。 */
async function openTasksTab(page: Page): Promise<void> {
  await page.getByRole('tab', { name: /^任务 \(/ }).click()
  await expect(page.locator('.ant-tabs-tabpane-active')).toBeVisible({ timeout: 15_000 })
}

/** 名册。 */
async function roster(request: APIRequestContext): Promise<EmployeeItem[]> {
  const data = await apiGet<{ employees: EmployeeItem[] }>(request, '/api/employees')
  return data.employees ?? []
}

/**
 * ⭐⭐ 拦下 `/api/chat` 的 SSE 流, 喂一条**带引用来源**的假流。
 *
 * ⚠️ 为什么必须用 **URL 判定函数**而不是 glob:
 *   vite dev server 把**源码模块**也放在同一个命名空间里
 *   (`/src/api/chat.ts`), 而带前缀通配的 glob 会把源码模块一起拦下来
 *   ⇒ 模块图当场断掉 ⇒ 整个外壳挂不上, 所有用例在第一步就红,
 *   症状极具欺骗性 (看起来像"登录态坏了")。
 *   ⇒ 只按 `pathname` 判: `/api/chat` 命中, `/src/api/chat.ts` 落选。
 *
 * ⚠️ SSE 的形状必须与后端 `_sse()` 一致:
 *   `data: {json}\n\n`, 事件之间空一行 —— XStream 按 `\n\n` 切块、
 *   按 `\n` 切行, 每行必须有 `:`。
 *
 * ⚠️ 必须带一个 `step` 事件: TraceRail 在
 *   `steps.length === 0 && !isStreaming` 时 return null ⇒ 只发 sources
 *   的话链路带连同引用面板一起消失, 什么也点不到。
 */
async function stubChatWithSources(page: Page, sources: unknown[]): Promise<void> {
  const events = [
    { type: 'thinking_start' },
    {
      type: 'reasoning',
      step: 'intent_recognition',
      label: '意图识别',
      desc: '判断用户想做什么',
    },
    {
      type: 'step',
      step: 'intent_recognition',
      label: '意图识别',
      desc: '判断用户想做什么',
      status: 'done',
      data: { intent: 'knowledge', intent_label: '知识查询' },
    },
    // ⚠️ 2026-12-08（切片 4 · 4-8）：这里原来有一行 `{ type: 'role', ... }` ——
    //   `role` 事件后端**从不下发**（退役类型）⇒ 前端已不再处理它 ⇒ 那行只是
    //   一条**假契约**，留着会让后来人以为角色身份是流里带来的。
    //   ⚠️ 本文件是 Playwright 场景，本机跑不了完整栈 ⇒ 本行改动**未实测**。
    { type: 'sources', sources, hidden: 0 },
    { type: 'token', content: '根据知识库文档, 结论如下。' },
    { type: 'thinking_end' },
  ]
  const body = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('')
  await page.route(
    (url) => url.pathname === '/api/chat',
    async (route) => {
      await route.fulfill({
        status: 200,
        headers: { 'content-type': 'text/event-stream; charset=utf-8' },
        body,
      })
    },
  )
}

// ============================================================
// 一、交办任务: 点进去 → 填表 → 创建 → 真的派出去
// ============================================================

test.describe('交办任务 · 后果必须看得见（浏览器级）', () => {
  test('⭐⭐⭐ 交办任务: 创建成功 → 有提示 → 任务真的在列表里 → 计数不退化', async ({
    page,
    request,
  }) => {
    const employees = await roster(request)
    expect(employees.length, '名册是空的 —— 没有可测的员工').toBeGreaterThan(0)
    const target = employees[0]

    await openEmployeeWorkspace(page, target.employee_id)
    await openTasksTab(page)

    // ---------- 入口 ----------
    const openBtn = page.getByRole('button', { name: /交办任务/ })
    await expect(openBtn, '有权限的用户看不到「交办任务」入口').toBeVisible({ timeout: 20_000 })
    await openBtn.click()

    const dialog = page.getByRole('dialog', { name: /交办任务给/ })
    await expect(dialog, '交办弹窗没打开').toBeVisible({ timeout: 15_000 })

    // ---------- 填表 → 创建 ----------
    const title = `${PREFIX}交办 ${Date.now().toString(36)}`
    await dialog.getByLabel('任务标题').fill(title)
    await dialog.getByRole('button', { name: /创\s*建/ }).click()

    // ---------- 后果 1: 有提示 (不是静默关掉弹窗) ----------
    await expect(
      page.getByText(/已交办给/),
      '交办成功后界面没有任何反馈 ⇒ 用户不知道到底派没派出去',
    ).toBeVisible({ timeout: 20_000 })

    // ---------- 后果 2: 任务真的出现在列表里 ----------
    await expect(
      page.getByText(title),
      '后端接了这个交办任务, 但它没出现在这个员工的任务列表里',
    ).toBeVisible({ timeout: 20_000 })

    // ---------- 后果 3: 计数**不退化**成「—」 ----------
    // ⚠️ 这条是本批最隐蔽的一条: 创建后的重载如果没带 employee_id,
    //   共享槽位的口径被冲掉 ⇒ 徽标从「共 N 个任务」退化成「—」,
    //   而提示文案还谎称「正在取这个员工的任务…」(其实请求早就结束了)。
    //
    // ---------- 与后端交叉核对 (第二个独立来源) ----------
    const backend = await apiGet<{ tasks: unknown[]; total: number }>(
      request,
      `/api/tasks?employee_id=${encodeURIComponent(target.employee_id)}`,
    )

    // ⭐⭐ 8-W: 页签上的计数是**异步到位**的 (任务列表回来之后才写进去) ——
    //   读一次就判会拿到「任务 (0)」⇒ **假红**。
    //   ⇒ 用会**重试**的 poll 判; "退化成「—」" 与 "与后端对不上" 合成一条 ——
    //     因为它们其实是**同一个**症状(数没到位), 分成两条判会假红。
    let shown = -1
    await expect
      .poll(
        async () => {
          const t = (await page.getByRole('tab', { name: /^任务 \(/ }).innerText()) || ''
          const n = Number(t.match(/\((\d+)\)/)?.[1])
          shown = Number.isNaN(n) ? -1 : n
          return shown
        },
        { timeout: 20_000, message: '任务页签的计数没解析出来(退化成「—」了)' },
      )
      .toBe(backend.total)
  })

  test('⭐⭐ 没有 task:create 的用户: 工作台既没有入口, 空态也不指死路', async ({
    page,
    request,
    browser,
  }) => {
    const employees = await roster(request)
    expect(employees.length).toBeGreaterThan(0)

    // 造一个**只有 task:read** 的自定义角色 + 用户
    // ⚠️ 必须用自定义角色: 系统角色按角色名也能判出来 ⇒ 缺陷看不见。
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    const roleName = `${PREFIX}只读角色 ${Date.now()}`
    const roleId = await createRole(page, roleName, ['perm_task_read'])
    const username = `${PREFIX}只读用户 ${Date.now()}`
    const password = await createUser(page, username, roleId)

    const baseURL = test.info().project.use.baseURL
    const { ctx: userCtx, page: userPage } = await freshContext(browser, baseURL)
    try {
      await loginAs(userPage, username, password)

      // 后端真的没给他 task:create (独立来源)
      const me = await userPage.evaluate(async () => {
        const token = localStorage.getItem('vrstaff_access_token')
        const res = await fetch('/api/auth/me', { headers: { Authorization: `Bearer ${token}` } })
        return res.json()
      })
      expect(me.permissions ?? [], '后端居然下了 task:create').not.toContain('task:create')

      await openEmployeeWorkspace(userPage, employees[0].employee_id)
      await openTasksTab(userPage)

      await expect(
        userPage.getByRole('button', { name: /交办任务/ }),
        '没有 task:create 的用户看见了「交办任务」 ⇒ 点它必然拿到 403',
      ).toHaveCount(0, { timeout: 15_000 })

      // 空态文案不许指向那个不存在的按钮
      const panel = userPage.locator('.ant-tabs-tabpane-active')
      await expect(
        panel,
        '空态文案提到了一个用户点不到的按钮 ⇒ 界面在指一条死路',
      ).not.toContainText('点右上角「交办任务」', { timeout: 10_000 })
    } finally {
      await userCtx.close().catch(() => undefined)
    }
  })
})

// ============================================================
// 二、引用来源 → 跳文档抽屉 → 看到那份文档
// ============================================================

test.describe('引用来源 · 点下去必须到得了那份文档（浏览器级）', () => {
  test('⭐⭐⭐ 点引用来源 → 文档抽屉打开, 且就是**那一份**文档', async ({ page, request }) => {
    // ---------- 造一份可引用的文档 ----------
    const docName = `${PREFIX}引用 ${Date.now().toString(36)}.md`
    const doc = await uploadProbeDocument(
      request,
      docName,
      ['# 引用探针', '', '唯一标识串: QUOTEPROBE-8891。'].join('\n'),
    )

    try {
      // ---------- 拦下 SSE, 喂一条带引用的假流 ----------
      await stubChatWithSources(page, [
        {
          title: doc.name,
          source: 'vector',
          score: 0.91,
          doc_id: doc.id,
          index: 1,
          cited: true,
        },
      ])

      await page.goto('/')
      await gotoModule(page, 'knowledge')
      const input = page.getByPlaceholder('输入您的问题...')
      await expect(input).toBeVisible({ timeout: 20_000 })
      await input.fill(`${PREFIX}引用探针问题`)
      await input.press('Enter')

      // ---------- 展开处理链路 (引用面板在展开态的下半段) ----------
      const rail = page.getByRole('button', { name: /的处理链路/ }).last()
      await expect(rail, '处理链路没渲染出来 ⇒ 引用面板无处安放').toBeVisible({ timeout: 60_000 })
      await rail.click()
      await expect(page.locator('.rail-expanded').last()).toBeVisible({ timeout: 20_000 })

      // ---------- 引用条目 ----------
      const chip = page.locator('.citation-chip').first()
      await expect(chip, '引用来源面板里没有条目').toBeVisible({ timeout: 20_000 })
      await chip.click()

      // ---------- 后果: 抽屉打开, 且就是那一份文档 ----------
      const detail = page.getByTestId('document-detail')
      await expect(detail, '点了引用来源, 文档抽屉没打开').toBeVisible({ timeout: 30_000 })

      // ⭐ 交叉核对: 抽屉里那份文档必须是我们引用的**那一份**
      //   (不是"抽屉里有某个文档" —— 那是断言自己)
      // ⭐⭐ 8-W: 改成会重试的断言(文档列表是异步拉回来的,
      //   抽屉先出现、名字后到 ⇒ 读一次会读到"找不到这份文档")
      await expect(
        detail,
        `抽屉里显示的不是被引用的那份文档 (期望 ${doc.id} / ${doc.name})`,
      ).toContainText(doc.name, { timeout: 30_000 })

      // ---------- 预览区: 有没有由后端 status 决定 ----------
      // ⚠️ 判据是"界面与后端一致", 不是"有没有都行":
      //   canPreview = status ∈ {ok, partial} (DocumentManager 同一套规则)。
      const previewable = doc.status === 'ok' || doc.status === 'partial'
      const inline = page.getByTestId('document-preview-inline')
      if (previewable) {
        await expect(
          inline,
          '这份文档后端说可以预览, 抽屉里却没有预览区 ⇒ 用户点了引用还是看不到内容',
        ).toBeVisible({ timeout: 30_000 })
      } else {
        await expect(
          inline,
          `后端说这份文档不可预览 (status=${doc.status}), 界面上却有预览区`,
        ).toHaveCount(0, { timeout: 10_000 })
      }
    } finally {
      await deleteProbeDocument(request, doc.id)
    }
  })
})

// ============================================================
// 三、文档原文件预览
// ============================================================

test.describe('文档原文件预览（浏览器级）', () => {
  test('⭐⭐ 总表里每一行的预览可点性, 必须与后端的 status 一致', async ({ page, request }) => {
    // ⚠️ e2e 隔离环境默认**一份文档都没有** ⇒ 必须先造一份,
    //   否则"交叉核对"根本无对象可比 (实测: 直接读列表拿到 0 条)。
    const docName = `${PREFIX}总表 ${Date.now().toString(36)}.md`
    const doc = await uploadProbeDocument(
      request,
      docName,
      ['# 总表探针', '', '唯一标识串: TABLEPROBE-4417。'].join('\n'),
    )

    try {
      const docs = await apiDocuments(request)
      expect(docs.length, '文档列表是空的 —— 没有可交叉核对的行').toBeGreaterThan(0)

      await page.goto('/')
      await gotoModule(page, 'knowledge')
      await page.getByTestId('rail-document-manager').click()
      const table = page.getByTestId('app-drawer-document')
      await expect(table, '文档总表抽屉没打开').toBeVisible({ timeout: 30_000 })

      // 后端说"这个文件的名字是可点的" ⇔ status ∈ {ok, partial}
      // ⚠️ 这条是**跨源交叉核对**, 不是"有没有都行":
      //   给一份导入失败的文档开预览入口 ⇒ 用户点进去看到的是一段报错;
      //   把可预览的文档藏起来 ⇒ 用户以为系统坏了。
      for (const d of docs.slice(0, 10)) {
        const row = table.getByRole('row').filter({ hasText: d.name }).first()
        if ((await row.count()) === 0) continue
        await expect(row, `总表里没有 ${d.name}`).toBeVisible({ timeout: 15_000 })

        const nameCell = row.getByText(d.name, { exact: false }).first()
        const roleAttr = await nameCell.getAttribute('role')
        const previewable = d.status === 'ok' || d.status === 'partial'
        expect(
          roleAttr,
          `文档 ${d.name} 的预览可点性与后端 status=${d.status} 不一致`,
        ).toBe(previewable ? 'button' : null)
      }
    } finally {
      await deleteProbeDocument(request, doc.id)
    }
  })

  test('⭐⭐ 总表里可预览的文档 → 点文件名 → 预览弹窗真的打开', async ({ page, request }) => {
    // ⚠️ e2e 隔离环境默认没有文档 ⇒ 自己造一份。
    const docName = `${PREFIX}预览 ${Date.now().toString(36)}.md`
    const doc = await uploadProbeDocument(
      request,
      docName,
      ['# 预览探针', '', '唯一标识串: PREVIEWPROBE-5523。'].join('\n'),
    )

    // ⚠️ 环境事实显式 skip (与 chat.spec.ts 的检索门同款):
    //   本机读不出 bge-m3 ⇒ 导入流水线到不了 ok/partial ⇒
    //   没有一份文档可以预览。**这不是产品缺陷**, 环境满足后自动恢复。
    test.skip(
      !(doc.status === 'ok' || doc.status === 'partial'),
      `本环境里没有一份可预览的文档 (导入流水线到不了 ok/partial —— 读不出嵌入模型权重, ` +
        `这份文档的 status=${doc.status})。这是环境事实, 不是产品缺陷; ` +
        `环境满足后本条自动恢复运行。`,
    )

    try {
      await page.goto('/')
      await gotoModule(page, 'knowledge')
      await page.getByTestId('rail-document-manager').click()
      const table = page.getByTestId('app-drawer-document')
      await expect(table).toBeVisible({ timeout: 30_000 })

      const row = table.getByRole('row').filter({ hasText: doc.name }).first()
      await expect(row, `总表里没有 ${doc.name}`).toBeVisible({ timeout: 20_000 })
      await row.getByText(doc.name, { exact: false }).first().click()

      // 预览弹窗 (antd Modal → role=dialog)
      const dialog = page.getByRole('dialog').last()
      await expect(dialog, '点了文件名, 预览弹窗没打开').toBeVisible({ timeout: 30_000 })
      await expect(dialog, '预览弹窗里没有这份文档的名字').toContainText(doc.name, {
        timeout: 15_000,
      })
    } finally {
      await deleteProbeDocument(request, doc.id)
    }
  })
})

// ============================================================
// 四、设置区不切模块
// ============================================================

test.describe('设置区 · 不换模块（浏览器级）', () => {
  test('⭐⭐ 在虚拟员工模块点「拓展」: 模块不许被换掉', async ({ page }) => {
    await openWorkforce(page)
    await expect(page.getByTestId('module-switch-workforce')).toHaveAttribute(
      'aria-selected',
      'true',
      { timeout: 10_000 },
    )

    await page.getByTestId('rail-settings-extensions').click()

    // ⭐ 画布换成了拓展页, 但**模块不许换** ——
    //   设置区视图的 module 是 null (views.ts), 归属当前模块。
    await expect(
      page.getByTestId('module-switch-workforce'),
      '点「拓展」把用户换到了另一个模块 ⇒ 画布被悄悄换掉了',
    ).toHaveAttribute('aria-selected', 'true', { timeout: 15_000 })
    await expect(page.getByTestId('module-switch-knowledge')).toHaveAttribute(
      'aria-selected',
      'false',
      { timeout: 10_000 },
    )

    // 左栏仍属于虚拟员工模块 (工位/编排/审批/观测那几组)
    await expect(
      page.getByTestId('rail-view-orchestration'),
      '点「拓展」后左栏换成了别的模块的分组',
    ).toBeVisible({ timeout: 15_000 })

    // 拓展页本身确实渲染出来了 (不是点了个寂寞)
    await expect(
      page.getByRole('columnheader', { name: '名称' }),
      '拓展页没渲染出来 —— 点了入口但什么都没发生',
    ).toBeVisible({ timeout: 20_000 })
  })
})
