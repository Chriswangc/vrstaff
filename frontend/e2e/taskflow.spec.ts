/**
 * ============================================================
 * taskflow.spec.ts — 数字员工主线的浏览器级闭环（浏览器级）
 * ============================================================
 *
 * ⭐ 这条用例守的是整个产品**最核心的那句话**: "数字员工会干活,
 *   干了要审批, 批完它自己接着干完。"
 *
 *   链路上游的每一层都有测试: 后端 tests_e2e/test_e2e_approval_loop.py
 *   验的是 **API**; 前端 vitest 验的是 **纯函数与 store**。
 *   而"用户能不能在浏览器上把这条链走完"—— 建任务、按运行、看到待批、
 *   点批准、看到任务完成 —— **从来没有人在浏览器里走过**。
 *
 *   原因不是没写, 是**写不出来**: 任务台当时没有"运行"入口,
 *   人工建的任务 due_at 为空(巡检只捞"到期"任务), 于是任务永远停在
 *   PENDING, 审批中心永远只有空态。整条链在浏览器这一层不可达。
 *
 * ⚠️ 为什么必须用**两个角色**:
 *   审批与执行是分离的(app/rbac.py: action:approve 只有 admin,
 *   action:execute 是 admin + editor), 而且**发起人不能自己批** ——
 *   自审批在纯函数层就被拦掉(403), API/定时/测试都逃不掉。
 *   所以这条用例是: **editor 发起并运行 → admin 批准**。
 *   这同时把"权限分离"这条安全属性在浏览器层验了一遍。
 *
 * ⚠️ 为什么超时给到 10 分钟:
 *   运行会真的进图 → 员工节点先做一次向量检索 → 隔离后端关掉了模型预热
 *   (VRSTAFF_DISABLE_MODEL_WARMUP=1), 冷加载 bge-m3 + reranker 要几十秒
 *   (磁盘慢时更久)。这是环境事实, 不是被测行为 —— 超时应当覆盖真实成本。
 *   本文件按文件名排在 chat.spec.ts **之后**, 那个文件的首条用例已经把
 *   模型热起来了; 单独跑本文件时则要自己扛这笔冷启动。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'

test.use({ storageState: AUTH_STATE_PATH })

/**
 * ⭐ 这组用例**不依赖向量检索**, 所以**不按检索能力 skip** (2026-10-21 实测后改)。
 *
 * 原来这里挂着 `test.skip(!RETRIEVAL_OK)`, 理由是"员工节点那一步向量检索会挂住"。
 * 但 2026-10-21 的实测直接**证伪**了这个前提: 在隔离环境里嵌入模型加载失败、
 * 向量路整路降级(只剩 BM25)的情况下, 这条用例**照样 14 秒跑通** ——
 * 建任务 → 运行 → 停在审批 → 批准 → 任务完成, 全程不需要向量召回。
 *
 * 所以它被跳过的唯一原因, 变成了"这台机器上有没有模型" ——
 * 而那与本组要守的"任务—审批—完成闭环"毫无关系。跳过的代价是真丢覆盖:
 * 数字员工最核心的那条闭环, 在资源紧张的机器上就没人验了。
 */

/** 任务标题: 每次运行唯一, 免得跟别的残留数据串味。 */
const TASK_TITLE = `E2E 探针：请为市场部张三提交一笔报销 ${Date.now()}`
/** 目标必须明确要求"实际提交" —— 停在只读查询上就不会产生审批单。 */
const GOAL =
  '请为市场部张三提交一笔报销: 金额 899 元, 类别 餐饮费。' +
  '要求实际提交进财务系统, 不要只查询政策。'

/** 登录。antd 双汉字按钮的可访问名带空格 → 用容忍空白的正则。 */
async function loginAs(page: Page, username: string, password: string): Promise<void> {
  console.log('[taskflow]   login: goto ...')
  await page.goto('/')
  console.log('[taskflow]   login: goto 完成')
  const userInput = page.getByPlaceholder('用户名')
  // ⚠️ 先确认"确实在登录页": 否则下面的 fill 会**无限等** —— Playwright 的
  //   action 默认没有超时(只有 navigation 与 expect 有), 于是"登录表单没出现"
  //   会表现成整条用例空转到超时, 而不是一句"没找到登录表单"。
  await expect(
    userInput,
    '这个浏览器里没有登录表单 —— 登录态很可能被继承了(storageState)',
  ).toBeVisible({ timeout: 10_000 })
  await userInput.fill(username, { timeout: 20_000 })
  console.log('[taskflow]   login: 用户名已填')
  await page.getByPlaceholder('密码').fill(password, { timeout: 20_000 })
  console.log('[taskflow]   login: 密码已填')
  await page.getByRole('button', { name: /登\s*录/ }).click({ timeout: 20_000 })
  console.log('[taskflow]   login: 已点登录')
  try {
    await expect(page.getByTestId('employee-card-finance')).toBeVisible({ timeout: 30_000 })
  } catch (e) {
    // ⚠️ 报错要带**页面上真正看到的东西**: 只说"元素没出现"的话,
    //   排查方向会跑偏到"名册没渲染", 而真实原因可能是"还在登录页"。
    const body = (await page.locator('body').innerText().catch(() => '')).slice(0, 300)
    throw new Error(`editor 登录后没进名册。页面可见文本: ${body}\n原始错误: ${e}`)
  }
}

/**
 * 用 admin 身份建一个 editor 用户, 返回它的初始密码。
 *
 * ⚠️ 走**页内 fetch** 而不是 page.request: 应用 token 在 localStorage,
 *   由 client.ts 手工拼 Authorization 头; page.request 不带这个头,
 *   会被 401 —— 而 401 在这里很容易被误读成"这个功能不存在"。
 */
async function createEditor(page: Page, username: string): Promise<string> {
  const out = await page.evaluate(async (name) => {
    const token = localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/admin/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        username: name,
        role_ids: ['role_editor'],
        must_change_password: false,
      }),
    })
    return { status: res.status, body: await res.text() }
  }, username)

  expect(out.status, `建 editor 用户失败: ${out.body}`).toBe(201)
  return JSON.parse(out.body).initial_password as string
}

/**
 * 在任务台建一条派给财务专员的任务。
 *
 * ⭐ 选员工只能走**键盘**: antd Select 的下拉是 rc-virtual-list,
 *   入场动效期间选项的 bounding box 是 0 —— "下拉容器可见 ≠ 选项可见",
 *   所以按可见性去点选项会永远失败(详见 workforce.spec.ts 的四种错法)。
 *   键盘路径是 rc-select 官方支持的, 不是绕过。
 *
 * ⚠️ 财务专员为什么是**第一项**: 后端 GET /api/employees 按 employee_id
 *   排序(finance < hr_assistant < it_support < ...), 前端按这个顺序渲染
 *   options, 于是 ArrowDown 一次 + Enter 选中的就是它。断言里写了
 *   "财务专员"字样 —— 选中错人时这里会立刻红, 而不是把任务派给 IT。
 */
async function createTask(page: Page, title: string, goal: string): Promise<void> {
  // 名册要先到, 否则下拉是空的(员工选项来自 store.employees)
  const roster = page.waitForResponse(
    (r) => r.url().includes('/api/employees') && r.status() === 200,
    { timeout: 30_000 },
  )
  await page.getByTestId('nav-tasks').click()
  await roster
  console.log('[taskflow] 名册已到, 任务台已开')
  await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })

  await page.getByRole('button', { name: '新建任务' }).click()
  const modal = page.getByRole('dialog')
  await expect(modal).toBeVisible({ timeout: 15_000 })
  console.log('[taskflow] 新建任务弹窗已开')

  await page.getByPlaceholder('例如: 提交 8 月差旅报销').fill(title)

  const selector = modal.locator('.ant-select-selector').first()
  await expect(selector).toBeVisible({ timeout: 15_000 })
  await selector.click()
  // ⚠️⚠️ 选第一项**不能**按 ArrowDown: rc-select 打开下拉时高亮的已经是
  //   第一项(索引 0), 再按一次 ArrowDown 会把高亮推到**第二项** ——
  //   实测按 ArrowDown+Enter 选出来的是「HR 助理」而不是「财务专员」。
  //   (workforce.spec.ts 的同名 helper 也一直选的是第二项, 只是它的断言
  //   正则太宽 —— /财务专员|HR|IT|.../ —— 才没暴露。)
  //   这里直接 Enter: 选中的就是当前高亮的第一项。
  await page.keyboard.press('Enter')
  await expect(selector, '没有选中财务专员 —— 派错人整条用例就白跑了').toContainText(
    '财务专员',
    { timeout: 10_000 },
  )
  console.log('[taskflow] 受理员工已选: 财务专员')

  await page.getByPlaceholder('做完什么算完成').fill(goal)
  await page.getByPlaceholder('可断言的完成条件').fill('财务系统里真的出现这笔报销')
  await modal.getByRole('button', { name: '确 定' }).click()
  await expect(modal).toBeHidden({ timeout: 15_000 })
  console.log('[taskflow] 任务已提交')
}

test.describe('数字员工闭环（浏览器级）', () => {
  test('⭐ editor 建任务并运行 → 停在审批 → admin 批准 → 任务完成', async ({ page, browser }) => {
    test.setTimeout(600_000)

    // ── 0) admin 造一个 editor ──────────────────────────────────────
    await page.goto('/')
    await expect(page.getByTestId('employee-card-finance')).toBeVisible({ timeout: 30_000 })
    const editorName = `e2e_editor_${Date.now()}`
    const editorPassword = await createEditor(page, editorName)
    console.log('[taskflow] editor 已建:', editorName)

    // ── 1) editor 登录并建任务 ─────────────────────────────────────
    // ⚠️⚠️⚠️ 手工 newContext() **会继承**配置里的 context 选项
    //   (use.storageState / use.baseURL) —— 实测确认, 不是"不继承"。
    //   于是这个"editor 浏览器"其实**带着 admin 的登录态**,
    //   界面上根本没有登录表单。
    //   症状极具欺骗性: 用例卡在"waiting for getByPlaceholder('用户名')",
    //   而报错完全看不出"这个浏览器已经是别人了"; 界面上明明是登录后的主界面。
    //   (实测: 这条用例因此空转了整整 10 分钟, 直到用例超时才暴露。)
    //   反过来也解释了"为什么任务一条都没建出来" —— 建任务的其实是 admin,
    //   **角色分离整个是假的**。
    // 修法: 显式把 baseURL 写出来(别指望它继承), 并且**清空** storageState。
    const baseURL = test.info().project.use.baseURL
    expect(baseURL, 'playwright 配置里没有 baseURL —— 用例没法自己开页面').toBeTruthy()
    const editorCtx = await browser.newContext({
      baseURL,
      storageState: { cookies: [], origins: [] },
    })
    const editor = await editorCtx.newPage()
    try {
      console.log('[taskflow] editor context 已建, baseURL =', baseURL)
      await loginAs(editor, editorName, editorPassword)
      console.log('[taskflow] editor 登录成功, url =', editor.url())
      await createTask(editor, TASK_TITLE, GOAL)
      console.log('[taskflow] 任务已建')

      const editorRow = editor.getByRole('row').filter({ hasText: TASK_TITLE })
      await expect(editorRow, '建完任务却不在任务台里').toBeVisible({ timeout: 30_000 })
      await expect(editorRow).toContainText('待规划', { timeout: 15_000 })

      // ── 2) 运行它: 任务应当推进到"等审批" ─────────────────────────
      // ⚠️ 这是整条链的**起跑线**: 以前任务台根本没有这个按钮, 任务
      //   建完就永远停在"待规划", 后面的审批/恢复全都够不着。
      //
      // ⚠️ 提示条只活约 3 秒(antd message 默认时长), 而"等审批"徽标的
      //   断言可能在它消失之后才结束 —— 那样就是"提示条从来没出现过"的
      //   假象。所以**先挂一个等待器**再点运行: 它在提示条出现的那一刻
      //   就 resolve, 之后无论多久去 await 它都还是成功。
      const toastPromise = editor.waitForSelector('text=/停在审批环节/', { timeout: 300_000 })
      await editorRow.getByRole('button', { name: /运\s*行/ }).click()
      console.log('[taskflow] 已点「运行」, 等任务推进')

      await expect(
        editor.getByRole('row').filter({ hasText: TASK_TITLE }),
        '运行之后任务没有进入"等审批" —— EXTERNAL 动作没有卡在风险闸上',
      ).toContainText('等审批', { timeout: 300_000 })

      // 前端自己也应该把这件事**说出来**(而不是只在数据里变了一下)
      await toastPromise
    } finally {
      // ⚠️ 关 context 不能无限等: 页面若正卡在一次导航上, close() 会一直挂着,
      //   于是"清理"变成了"整轮测试卡住", 报错信息还指向一个无关的地方。
      //   超时就放弃 —— 浏览器夹具收尾时会把残留 context 一起关掉。
      await Promise.race([
        editorCtx.close().catch(() => undefined),
        new Promise((r) => setTimeout(r, 5_000)),
      ])
    }

    // ── 3) admin 在审批中心看到待办 ─────────────────────────────────
    await page.getByTestId('nav-approvals').click()
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })

    const approvalRow = page.getByRole('row').filter({ hasText: TASK_TITLE })
    await expect(
      approvalRow,
      '审批中心没有这条待办 —— 审批单没被自动创建, 或者列表没刷新',
    ).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText('当前没有待审批的动作')).toHaveCount(0)

    // ── 4) 批准 → 动作重放 → 任务收敛 DONE ──────────────────────────
    await approvalRow.getByRole('button', { name: '批准' }).click()

    await expect(
      page.getByText('当前没有待审批的动作'),
      '批准之后待办还在 —— 审批中心没刷新, 用户会以为没批成功而重复批',
    ).toBeVisible({ timeout: 60_000 })

    // ── 5) 任务真的完成了, 而且动作账本里有那条已执行的动作 ─────────
    await page.getByTestId('nav-tasks').click()
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
    const adminRow = page.getByRole('row').filter({ hasText: TASK_TITLE })
    await expect(
      adminRow,
      '批准之后任务没有走到"已完成" —— 审批定案后没有驱动恢复执行',
    ).toContainText('已完成', { timeout: 60_000 })

    // 点开看动作账本: 外部副作用那行必须是 EXECUTED(不是还挂着 PENDING_APPROVAL)
    await adminRow.click()
    const ledger = page.locator('.ant-card', { hasText: '动作账本' })
    await expect(ledger).toBeVisible({ timeout: 20_000 })
    await expect(
      ledger.getByText('EXECUTED'),
      '动作账本里没有 EXECUTED —— 批准之后动作没被重放',
    ).toBeVisible({ timeout: 20_000 })
    await expect(ledger.getByText('外部副作用')).toBeVisible({ timeout: 10_000 })
  })
})
