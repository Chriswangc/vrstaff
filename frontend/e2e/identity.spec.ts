/**
 * ============================================================
 * identity.spec.ts — 员工身份回归（浏览器级）
 * ============================================================
 *
 * ⭐ 这套用例守的正是 AGENTS.md §D 那起事故的**前端视角**。
 *
 *   事故形态（2026-10-03）：在某个岗位的名册卡上写着 A 领域的词，
 *   打开工作台问"你能干什么"，收回的是"我是企业内部知识库助手，
 *   主要帮你处理：1. 查系统文档 2. 故障排查…"。
 *
 *   为什么后端 E2E 与 vitest 都拦不住:
 *     · backend/tests_e2e 验的是 **API 返回的 duties** —— 那是绿的
 *     · frontend/tests/chatEmptyState.test.ts 验的是 **纯函数** —— 也是绿的
 *     · 漏掉的正是中间那一段: **组件有没有把 employee 传进去**、
 *       API 的 employee_id 有没有进请求、渲染出来到底是不是这段文字。
 *       这三件事只有真实浏览器看得见。
 *
 * ⭐⭐⭐ 2026-12-08（切片 4 · 4-11）: 岗位 id 全部改成**包驱动的现役员工**。
 *   旧画像（`app/domain/profiles`，切片 1 随旧编排删掉）里有
 *   `finance` / `sales` / `ops` 这些岗位；现在的名册由**领域包**派生
 *   （IT 包 = `it_support` + `hr_assistant`；HR 包 = `hr_assistant`）
 *   ⇒ 指向 `finance` 的断言**永远红**，因为**那个员工已经不存在了**。
 *   ⇒ 断言纪律也随之升级：
 *     · 名册那条**不再写死岗位 id** ⇒ 直接问后端 `/api/employees`
 *       要名册，再逐个断言卡片在 ⇒ **换垂类不用改这条用例**；
 *     · 「说人话」那条锚定**现役岗位的语义**（HR 助理说 HR 的话，
 *       IT 服务台说 IT 的话），并**互相不许串**（身份漂移）。
 *
 * 断言纪律（与 backend/tests_e2e 一致）:
 *   锚定**岗位语义**（欢迎语里有本岗位的词 / 没有别的域的词），
 *   不断言完整文案 —— 文案会随产品迭代调整，锚死只会制造假红。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

/** ⭐ 现役岗位 id（**由包派生** —— 见各包 `pack.yaml` 的 employees[]）。 */
const IT_EMPLOYEE_ID = 'it_support'
const HR_EMPLOYEE_ID = 'hr_assistant'

/** 人事岗位必须说人事的话。 */
const HR_KEYWORDS = ['入职', '转正', '请假', '薪酬', '人事', '假期', '考勤', '报销']
/** IT 域的标志性文案 —— 出现在 HR 工作台就是身份漂移（§D 事故同形）。 */
const IT_DOMAIN_MARKERS = ['故障排查', '支付网关', 'VPN', '工单']
/** 人事域的标志性文案 —— 出现在 IT 工作台就是身份漂移（反向同形）。 */
const HR_DOMAIN_MARKERS = ['入职', '转正', '请假', '薪酬', '考勤']

/** 已登录上下文(globalSetup 已备好 storageState)。 */
test.use({ storageState: AUTH_STATE_PATH })

/** 取某个员工工作台空态的可见文本。 */
async function workspaceText(page: Page, employeeId: string): Promise<string> {
  // ⭐ 2026-10-29 双模块 IA: 名册卡阵在「虚拟员工」模块的「全部员工」画布上,
  //   **不是首屏**(首屏是知识库对话)。所以要先切过去, 否则点不到员工卡。
  await gotoView(page, 'employees')
  await page.getByTestId(`employee-card-${employeeId}`).click()
  // 空态欢迎语: 等它出现(不要用固定 sleep —— 那既慢又脆)
  await expect(page.getByTestId('chat-empty-welcome')).toBeVisible({ timeout: 20_000 })
  // ⭐⭐ 8-W: 这里是**提取**整页文本(用于关键词比对), 不是拿它判"某句话在不在" ——
  //   判"在不在"的地方必须用会重试的 toContainText (见本文件其余断言)。
  return (await page.locator('body').innerText()) || '' // e2e-allow: 提取整页文本做关键词比对
}

test.describe('员工身份（浏览器级）', () => {
  test('名册画布渲染出**名册里的全部**员工卡片', async ({ page }) => {
    await page.goto('/')
    // ⭐ 名册现在是「虚拟员工 → 工位组 → 全部员工」的**画布**, 不是首屏。
    //   (曾有版本首屏是对话, 于是"员工是一等对象"在界面上根本看不到。)
    await gotoView(page, 'employees')

    // ⭐⭐ 岗位 id **不写死** ⇒ 直接问后端要名册(名册由**包**派生)
    //   ⇒ 换一个垂类不用改这条用例(「换一个垂类不改产品代码」在浏览器层的同款要求)。
    // ⚠️ 令牌在 **localStorage** 里 ⇒ 必须走 `page.evaluate` 里的 fetch
    //   (page.request 不会带 Authorization 头 ⇒ 会 401)。
    const ids = await page.evaluate(async () => {
      const token = localStorage.getItem('vrstaff_access_token')
      const resp = await fetch('/api/employees', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!resp.ok) return null
      const body = (await resp.json()) as { employees?: { employee_id: string }[] }
      return (body.employees ?? []).map((e) => e.employee_id)
    })
    expect(ids, '拿不到名册(/api/employees) ⇒ 断言无从谈起').toBeTruthy()
    expect(ids!.length, '名册是空的 ⇒ 这条用例的前提不成立(不是"通过")').toBeGreaterThan(0)

    for (const id of ids!) {
      await expect(page.getByTestId(`employee-card-${id}`)).toBeVisible({ timeout: 20_000 })
    }
    // 现役的两个岗位(ID 来自包 ⇒ 断言它们在, 不写死文案)
    for (const id of [IT_EMPLOYEE_ID, HR_EMPLOYEE_ID]) {
      await expect(page.getByTestId(`employee-card-${id}`)).toBeVisible({ timeout: 20_000 })
    }
  })

  test('⭐ 首屏是**知识库对话**, 不是名册 (两个模块的默认画布各归各位)', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    // 名册不在首屏 —— 它在另一个模块的画布上
    // ⚠️ 用**前缀选择器**而不是某个具体岗位 id ⇒ 换垂类也不用改这条断言
    await expect(page.locator('[data-testid^="employee-card-"]')).toHaveCount(0)
  })

  test('⭐ HR 助理工作台的空态说 HR 的话, 且**不混** IT 域文案（2026-10-03 事故回归）', async ({
    page,
  }) => {
    await page.goto('/')
    const text = await workspaceText(page, HR_EMPLOYEE_ID)

    // 1) 必须出现人事语义
    expect(
      HR_KEYWORDS.some((kw) => text.includes(kw)),
      `HR 助理工作台没有任何人事语义词: ${text.slice(0, 400)}`,
    ).toBe(true)

    // 2) 绝不能出现 IT 域标志文案 —— 这正是事故当时的形态
    for (const marker of IT_DOMAIN_MARKERS) {
      expect(
        text.includes(marker),
        `HR 助理工作台混入了 IT 域文案 "${marker}"（身份漂移?）: ${text.slice(0, 400)}`,
      ).toBe(false)
    }

    // 3) 推荐词必须来自 duties, 而不是领域推荐词。
    //    duties 为空时**留空数组**（§D: 在员工对话框里摆别家领域的推荐词,
    //    比什么都不摆更糟）。所以这里只断言"没有 IT 域推荐词"。
    //
    // ⭐⭐⭐ 8-V 修正: 原写法是 `if (await suggestions.count()) { …否定断言… }`
    //   —— 那是**空跑**: count 是**读一次**的, 推荐词**还没渲染**时它是 0
    //   ⇒ 整块被跳过 ⇒ 那条否定断言**从未执行**。
    //   ⇒ 修法: ① 先等**空态本身**渲染出来(下面 welcome 那句)——
    //        此刻推荐词要么在、要么确实没有, DOM 已定;
    //      ② 否定断言**不再放在条件里** —— 用 allInnerTexts() 一次性取全部
    //        (元素不存在时返回 [] ⇒ 校验空串 ⇒ 恒真, 而那正是
    //         "确实没有推荐词"的正确结果) ⇒ 断言永远**执行**, 不再被跳过。
    const welcome = page.getByTestId('chat-empty-welcome')
    await expect(welcome).toContainText('HR')

    const suggestionText = (await page.getByTestId('chat-empty-suggestions').allInnerTexts()).join(
      ' ',
    )
    for (const marker of IT_DOMAIN_MARKERS) {
      expect(
        suggestionText,
        `推荐词混入 IT 域文案 "${marker}"（§D 事故同形）`,
      ).not.toContain(marker)
    }
  })

  test('⭐ 不同员工的工作台空态互不相同（而且不互相串域）', async ({ page }) => {
    await page.goto('/')
    const it = await workspaceText(page, IT_EMPLOYEE_ID)

    // 换一个员工 (workspaceText 自己会切回名册画布)
    const hr = await workspaceText(page, HR_EMPLOYEE_ID)

    // 两个岗位的空态若一字不差, 说明身份压根没跟着员工切换
    expect(it).not.toBe(hr)
    expect(hr).toMatch(/入职|转正|请假|薪酬|假期|人事|考勤|HR/i)
    // ⭐ 反向: IT 工作台也不许混进人事域的标志词（身份漂移的另一半）
    for (const marker of HR_DOMAIN_MARKERS) {
      expect(
        it.includes(marker),
        `IT 服务台工作台混入了人事域文案 "${marker}"（身份漂移?）: ${it.slice(0, 400)}`,
      ).toBe(false)
    }
  })

  test('工作台受理条在对话后显示该员工而不是通用人设', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'employees')
    await page.getByTestId(`employee-card-${HR_EMPLOYEE_ID}`).click()

    // ⚠️ 受理条是**条件渲染**的 (EmployeeActivityBar.tsx:32): 没有员工、
    //   没有动作、没有审批时返回 null(刻意"不留一条空条")。而
    //   `activeEmployee` 是 SSE 的 employee 事件才设置的 —— 空闲时没有。
    //   所以必须在**发过一条消息之后**断言, 否则测的是一个不存在的东西。
    //   ⚠️ testid 用真实存在的 `employee-activity`, 不要凭印象写名字:
    //   写错的 testid 会让断言永远失败, 或永远通过。
    await page.getByRole('textbox').fill('入职需要准备哪些材料?')
    await page.getByRole('textbox').press('Enter')

    const activityBar = page.getByTestId('employee-activity')
    await expect(activityBar).toBeVisible({ timeout: 30_000 })
    // 受理人必须写着这位员工 —— 事故当时显示的是"小助手"
    await expect(activityBar).toContainText('HR 助理')
  })
})

test.describe('登录（浏览器级）', () => {
  // ⚠️ 这两条**不用**复用登录态: 它们守的就是登录这件事本身
  test.use({ storageState: { cookies: [], origins: [] } })

  /**
   * ⭐ antd 会给**双汉字**按钮插入空格: `<Button>登录</Button>` 的可访问名
   *   实际是 "登 录" 而不是 "登录"(CJK 排版规则)。用精确文本匹配会一直
   *   等不到元素 → 60s 超时, 而且报错完全看不出是"少了个空格"。
   *   这里用正则容忍中间空白。
   */
  const LOGIN_BUTTON = { name: /登\s*录/ }

  test('登录页可用正确凭据登录并进入首屏', async ({ page }) => {
    const password = process.env.E2E_ADMIN_PASSWORD
    expect(password, 'globalSetup 未提供 E2E_ADMIN_PASSWORD').toBeTruthy()

    await page.goto('/')
    await page.getByPlaceholder('用户名').fill('admin')
    await page.getByPlaceholder('密码').fill(password!)
    await page.getByRole('button', LOGIN_BUTTON).click()

    // 登录后首屏 = 知识库对话 (2026-10-29 双模块 IA: 知识库是默认模块)
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    // 应用外壳真的挂上了 (不是还停在登录页)
    await expect(page.getByTestId('module-rail')).toBeVisible()
  })

  test('错误凭据停在登录页并给出提示', async ({ page }) => {
    await page.goto('/')
    await page.getByPlaceholder('用户名').fill('admin')
    await page.getByPlaceholder('密码').fill('definitely-wrong-password')
    await page.getByRole('button', LOGIN_BUTTON).click()

    // ⭐ 登录失败不该"看起来成功" —— **应用外壳**不该出现。
    //   ⚠️ 这里不能断言"名册卡片不存在": 新 IA 的首屏是知识库对话,
    //   名册在另一个模块的画布上, 它本来就该是 0 —— 那条断言会**恒真**,
    //   变成一条什么都不守的假绿。真正能区分成败的是"外壳有没有挂上"。
    await expect(page.getByTestId('module-rail')).toHaveCount(0)
    await expect(page.getByPlaceholder('密码')).toBeVisible()
  })
})
