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
import { gotoView } from './nav'
import { loginAs, createUser, freshContext } from './roles'
// ⭐ 动作结局的**文案真相源**在前端（stores/workforce.ts::ACTION_LABELS）。
//   这里直接引用它，而不是写死「已执行」——
//   写死字符串的话，措辞一改这条用例就假红；引用真相源则永远与界面同源。
//   （e2e 里 import 前端模块是既成做法：dagCanvas.spec.ts 就 import 了 dagTopology。）
import { ACTION_LABELS } from '../src/stores/workforce'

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
const TASK_TITLE = `E2E 探针：请为市场部张三提交一张工单 ${Date.now()}`
/**
 * ⭐⭐ 目标必须带**工单口令** —— 那是假 LLM 侧的条件剧本键。
 *
 *   为什么: 现在唯一能产生 **EXTERNAL** 动作的，是 **IT 包自带的工单工具**
 *   （`mcp_it_ticketing_submit_ticket`，EXTERNAL 档 ⇒ 动作真的停在风险闸上）。
 *   假 LLM 只有在目标里带 `HARNESS_TICKET_TOKEN` 时才会调它
 *   （否则**每个**任务都会卡在审批上 ⇒ 其它 e2e 全被污染 ⇒ 故意条件化）。
 *   ⇒ 口令由**假 LLM 侧**交出（globalSetup → `E2E_TICKET_TRIGGER`），
 *     用例侧**不复制**（两边各写一份 = 第二真相源 ⇒ 改一边就静默失配）。
 */
const TICKET_TRIGGER = process.env.E2E_TICKET_TRIGGER ?? ''

/** 目标必须明确要求"实际提交" —— 停在只读查询上就不会产生审批单。 */
const GOAL = `${TICKET_TRIGGER} 请为市场部张三提交一张工单: 标题「报销流程咨询」, 紧急度 P2。要求实际提交进工单系统, 不要只查询政策。`

/**
 * ⭐ 登录 / 造 editor 的实现**住在 roles.ts** —— 批次 8-F 起, 审批中心的
 *   用例也要用"两个角色", 两边各抄一份就是**第二真相源**(改了一边, 另一边
 *   静默失配, 症状是"权限分离整个是假的")。
 */

/**
 * 在任务台建一条派给财务专员的任务。
 *
 * ⭐ 选员工只能走**键盘**: antd Select 的下拉是 rc-virtual-list,
 *   入场动效期间选项的 bounding box 是 0 —— "下拉容器可见 ≠ 选项可见",
 *   所以按可见性去点选项会永远失败(详见 workforce.spec.ts 的四种错法)。
 *   键盘路径是 rc-select 官方支持的, 不是绕过。
 *
 * ⚠️ 为什么受理人必须是 **IT 服务台**（`it_support`）而不是名册第一项:
 *   后端 GET /api/employees 按 employee_id 排序
 *   (hr_assistant < it_support), 前端按这个顺序渲染 options。
 *   ⭐ **工单工具（EXTERNAL 档）只绑在 `it_support` 身上**
 *   (IT 包的 employees[].tools = [it_forensics, it_ticketing])
 *   ⇒ 派给第一项(HR 助理) ⇒ 工作者拿不到那个工具 ⇒ 动作不发生
 *     ⇒ 任务直接走完 ⇒ 永远等不到「等审批」⇒ 整条用例变成假绿。
 *   ⇒ 这里 ArrowDown 一次 + Enter ⇒ 选中第二项 = IT 服务台;
 *     断言里写了「IT 服务台」字样 —— 选中错人时这里会立刻红。
 */
async function createTask(page: Page, title: string, goal: string): Promise<void> {
  // 名册要先到, 否则下拉是空的(员工选项来自 store.employees)
  const roster = page.waitForResponse(
    (r) => r.url().includes('/api/employees') && r.status() === 200,
    { timeout: 30_000 },
  )
  await gotoView(page, 'tasks')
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
  // ⚠️⚠️ 选**第二项**: 名册按 employee_id 排序 ⇒ 第一项是 `hr_assistant`
  //   (HR 助理)、第二项是 `it_support` (IT 服务台)。
  //   ⭐ **必须**是 IT 服务台 —— **工单工具只绑在它身上**
  //   (IT 包的 employees[].tools = [it_forensics, it_ticketing])
  //   ⇒ 派给别人 ⇒ 工作者根本拿不到那个 EXTERNAL 工具 ⇒ 任务直接走完
  //     ⇒ 不会停在审批上 ⇒ 这条用例测的是"没有审批单时的空态" = **假绿**。
  //   ⚠️ rc-select 打开下拉时高亮**已经是第一项** ⇒ 直接 Enter 会选到
  //   第一项 ⇒ 必须先 ArrowDown 把高亮推到第二项。
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(selector, '没有选中 IT 服务台 —— 派错人整条用例就白跑了').toContainText(
    'IT 服务台',
    { timeout: 10_000 },
  )
  console.log('[taskflow] 受理员工已选: IT 服务台')

  await page.getByPlaceholder('做完什么算完成').fill(goal)
  await page.getByPlaceholder('可断言的完成条件').fill('工单系统里真的出现这张工单')
  await modal.getByRole('button', { name: '确 定' }).click()
  await expect(modal).toBeHidden({ timeout: 15_000 })
  console.log('[taskflow] 任务已提交')
}

test.describe('数字员工闭环（浏览器级）', () => {
  test('⭐ editor 建任务并运行 → 停在审批 → admin 批准 → 任务完成', async ({ page, browser }) => {
    test.setTimeout(600_000)

    // ── 0) admin 造一个 editor ──────────────────────────────────────
    await page.goto('/')
    // ⭐ 应用外壳挂上了 ⇒ 登录态有效 (首屏是知识库对话, 名册在另一个模块的画布上)
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    const editorName = `e2e_editor_${Date.now()}`
    const editorPassword = await createUser(page, editorName, 'role_editor')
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
    //   (实现已抽到 roles.ts::freshContext —— 审批中心的用例也要开"干净"的浏览器。)
    const baseURL = test.info().project.use.baseURL
    const { ctx: editorCtx, page: editor } = await freshContext(browser, baseURL)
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
    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })

    const approvalRow = page.getByRole('row').filter({ hasText: TASK_TITLE })
    await expect(
      approvalRow,
      '审批中心没有这条待办 —— 审批单没被自动创建, 或者列表没刷新',
    ).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText('当前没有待审批的动作')).toHaveCount(0)

    // ── 4) 批准 → 动作重放 → 任务收敛 DONE ──────────────────────────
    //
    // ⭐⭐⭐ **必须把待批单批完**（2026-12-08 浏览器级实测修正）：
    //   harness 的计划有**多步**，**每一步都可能停在审批闸上** ⇒
    //   批准第 1 条之后，第 2 步会**再**停一次 ⇒ 只批一次会停在半路。
    //   （后端 E2E 早就知道这件事：`tests_e2e/test_e2e_approval_loop.py`
    //    的 `_decide_all_pending` 写成循环，理由就写在那段注释里 ——
    //    本文件是同一件事的浏览器层。）
    //
    // ⚠️ 症状极具欺骗性：第 2 条待办的**任务标题与第 1 条一模一样**
    //   ⇒ 「这一条还在」的判据永远成立 ⇒ 看起来像"批准没生效"，
    //   实际第一条**批生效了**，只是又来一条 ⇒ 只批一条 = 永远批不完。
    //   ⇒ 判据必须落在**审批单号**（行首那个 `#N`）上，而不是整行标题。
    //
    // ⚠️⚠️ 8-X 复盘实测: 判据必须是「**这一条**待办消失了」,
    //   **不是**「整张表空了」。
    //   原因: 审批中心列的是**所有**待批单 —— 别的用例(editor 发起、admin 批)
    //   留下的**合法**待批单也在表里 ⇒ 「整表空」这条判据在共享数据下
    //   **永远不成立**, 而症状是「批准之后待办还在」⇒ 与真正的病因
    //   (判据取错了集合)隔了三层, 极难定位。
    //   ⇒ 仓库既有约定(e2e/approvals.spec.ts):「按**自己那条**判定消失(不按全局空态)」。
    //
    // ⚠️⚠️ 窗口**必须**与被测时间尺度同量级:
    //   批准请求是**同步**的 —— 后端在同一个请求里驱动恢复(`resume_after_decision`),
    //   恢复要重跑一次员工节点(向量检索; 本机 bge-m3 权重读不出 ⇒ 降级到 BM25,
    //   实测几十秒) ⇒ **整个 POST 的时长就是恢复的时长**。
    //   ⇒ 前端只有等 POST 返回后才会刷新待办列表 ⇒ 窗口小于恢复时长就必然假红。
    //   ⇒ 窗口 180s: 覆盖"降级检索 + 机器有负载"的真实上界。
    //
    // ⭐ 「还剩几条待批」用**接口**数（按 task_title 精确过滤），不用界面上的行数:
    //   界面行数在列表刷新那一瞬可能是空的 ⇒ 拿它当循环条件会**随机早退**
    //   （早退 ⇒ 任务卡在"等审批" ⇒ 后面那条断言必红，而病因看着像产品坏了）。
    //   界面层仍然断言「批完这一条 ⇒ **它**从待办里消失」与「任务收敛已完成」。
    //   ⚠️ 令牌在 localStorage ⇒ 必须走 page.evaluate 里的 fetch
    //   （page.request 不带 Authorization 头 ⇒ 401）。
    const pendingIds = async (): Promise<number[]> =>
      page.evaluate(async (title) => {
        const token = localStorage.getItem('vrstaff_access_token')
        const resp = await fetch('/api/approvals?status_filter=pending', {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        })
        if (!resp.ok) return []
        const body = (await resp.json()) as {
          approvals?: { id: number; task_title?: string }[]
        }
        return (body.approvals ?? [])
          .filter((a) => a.task_title === title)
          .map((a) => a.id)
      }, TASK_TITLE)

    for (let round = 0; round < 5; round++) {
      const ids = await pendingIds()
      if (ids.length === 0) {
        console.log('[taskflow] 待批单批完了')
        break
      }
      const id = ids[0]
      console.log(`[taskflow] 批准审批单 #${id} (第 ${round + 1} 轮)`)
      // 定位到**这一条**（按单号）⇒ 不靠"第一条/最后一条"这种位置假设
      const row = page
        .getByRole('row')
        .filter({ hasText: TASK_TITLE })
        .filter({ hasText: `#${id}` })
      await expect(row, '审批中心没有这条待办 —— 审批单没被自动创建, 或者列表没刷新').toBeVisible({
        timeout: 30_000,
      })
      await row.getByRole('button', { name: '批准' }).click()

      await expect(
        page.getByText(`#${id}`, { exact: true }),
        `批准之后审批单 #${id} 还在 —— 审批中心没刷新, 用户会以为没批成功而重复批`,
      ).toHaveCount(0, { timeout: 180_000 })
    }
    // ⭐ 批完 ⇒ 这条任务**不该**再有待批单
    expect(await pendingIds(), '所有待批单都批完了, 这条任务却还挂在审批中心').toHaveLength(0)

    // ── 5) 任务真的完成了, 而且动作账本里有那条已执行的动作 ─────────
    await gotoView(page, 'tasks')
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
    const adminRow = page.getByRole('row').filter({ hasText: TASK_TITLE })
    await expect(
      adminRow,
      '批准之后任务没有走到"已完成" —— 审批定案后没有驱动恢复执行',
    ).toContainText('已完成', { timeout: 60_000 })

    // 点开看动作账本: 外部副作用那行必须是「已执行」(不是还挂着「待审批」)
    //
    // ⭐ 8-N(G-24) 之后界面不再显示原始英文枚举 ⇒ 这条断言原来钉的
    //   `getByText('EXECUTED')` 守的是**搬走前的写法**，必须跟着改成
    //   「引用文案真相源 + 同时钉住新行为」，而不是把产品改回英文。
    await adminRow.click()
    const ledger = page.locator('.ant-card', { hasText: '动作账本' })
    await expect(ledger).toBeVisible({ timeout: 20_000 })
    // ⭐ 用 `.first()`: 计划有多步 ⇒ 每一步各有一条动作 ⇒ 批准完会留下
    //   **多条**「已执行」行(实测 2 条) ⇒ 直接 getByText 会撞 strict mode
    //   (resolved to 2 elements) ⇒ 那是**断言写法**过期, 不是产品缺陷。
    await expect(
      ledger.getByText(ACTION_LABELS.EXECUTED).first(),
      '动作账本里没有「已执行」 —— 批准之后动作没被重放',
    ).toBeVisible({ timeout: 20_000 })
    // ⭐ 顺带钉住 G-24: 原始英文枚举不得出现在界面上(同表「风险」列已是中文)。
    await expect(
      ledger.getByText('EXECUTED'),
      '动作账本里出现了原始英文枚举 EXECUTED —— 界面在把内部标识当人话显示',
    ).toHaveCount(0)
    await expect(ledger.getByText('外部副作用').first(), '动作账本里没有「外部副作用」这一档').toBeVisible({
      timeout: 10_000,
    })
  })
})
