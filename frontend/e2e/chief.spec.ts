/**
 * chief.spec.ts — 主管·首页（ChiefHome）专项浏览器级回归 (2026-11-02)
 *
 * 与 shell.spec.ts「主管首页」块的分工（互补, 不重复）:
 *   shell 守外壳契约的五个点（区块渲染/团队卡直达/任务台入口/常见问题/
 *   开始对话）—— 那是 IA 重塑批次顺手覆盖的;
 *   本文件补它没覆盖的四处:
 *     ① 快捷入口的另外两路（审批中心 / 虚拟办公室）
 *     ② 常见问题的**回答半程**（shell 只守到"问题进了用户气泡",
 *        没守"真的得到了回答" —— 跳转两半之外还有问答闭环）
 *     ③ 首页渲染细节（常见问题区是数据驱动, 没到不渲染 —— 也得有浏览器级守卫）
 *     ④ 名册降级诚实性的浏览器级验证（8-Y: 接口挂了必须说「取不到」,
 *        不能整块消失 —— vitest 守组件逻辑, 这里守真接口路径上的表现）
 *
 * 纪律对齐 docs/e2e-testing.md §10: 断言落在标志性元素而非 URL（SPA 不改 URL）;
 * 等待只用 web-first assertions; .first() 每处附歧义理由。
 */
import { expect, test, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

/** 名册列表接口（workforce store 的 loadRoster）。降级用例要拦的正是它。 */
const ROSTER_URL = /\/api\/employees(\?.*)?$/

/** 统一入口: 首页 → 虚拟员工模块 → 主管。落地判据 = chief-home 本体可见。 */
async function gotoChief(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'chief')
  await expect(page.getByTestId('chief-home')).toBeVisible({ timeout: 20_000 })
}

// ============================================================
// 一、首页渲染（数据驱动区块真的到货）
// ============================================================

test.describe('主管首页渲染（浏览器级）', () => {
  test('身份卡 / 能力条恰好四条 / 常见问题区 / 团队速览成员卡 ≥1', async ({ page }) => {
    await gotoChief(page)

    await expect(page.getByTestId('chief-hero')).toBeVisible()
    const abilities = page.getByTestId('chief-abilities')
    await expect(abilities).toBeVisible()
    // 能力条 = 派单 / 咨询 / 综合作答 / 过程留痕, 固定四条 —— 少一条就是能力被删了
    // （同 shell.spec 的 '> div' 直接子元素断言: 卡片是一层 div）
    // ⭐ 2026-11-19 批次 UX-v3 (设计 P0-9): 三条 → **四条** ——
    //   主管页四个区块共用同一个列数 token (--card-cols = 4), 三条时第四格空着
    //   ⇒ 这一行比别行短一截、右缘对不齐。
    //   ⇒ 断言同步改到 4 (改的是**规格**, 不是"迁就实现": 设计规范 §5 P0-9
    //   明确要求「能力条/快捷入口各补到 4 条」)。
    await expect(abilities.locator('> div')).toHaveCount(4)

    // 常见问题区是**数据驱动**（profile 的建议词）: 接口到了就必须渲染。
    // shell 只在点击用例里顺带等过它, 这里把它钉成独立契约。
    await expect(page.getByTestId('chief-suggestions-section')).toBeVisible({
      timeout: 20_000,
    })

    const team = page.getByTestId('chief-team-section')
    await expect(team).toBeVisible({ timeout: 20_000 })
    const members = team.locator('[data-testid^="chief-member-"]')
    // e2e 后端真返 7 员工名册 —— 至少 1 张卡 = 名册真的进了页面
    await expect(members.first()).toBeVisible()
    expect(await members.count(), '团队速览一张成员卡都没有 —— 名册没落地').toBeGreaterThanOrEqual(
      1,
    )
  })
})

// ============================================================
// 二、开始对话（身份卡上的主 CTA）
// ============================================================

test.describe('主管首页 · 开始对话（浏览器级）', () => {
  test('「开始对话」→ 进主管对话视图, 输入框是空的', async ({ page }) => {
    await gotoChief(page)
    await page.getByTestId('chief-start-chat').click()

    const input = page.getByPlaceholder('输入您的问题...')
    await expect(input).toBeVisible({ timeout: 20_000 })
    // 没点常见问题, 输入框不该被任何残留问题污染
    await expect(input).toHaveValue('')
    // 落地的是**主管对话**的空态（chat 视图标志性元素）, 不是别的工作台
    await expect(page.getByTestId('chat-empty-welcome')).toBeVisible({ timeout: 20_000 })
  })
})

// ============================================================
// 三、常见问题: 跳转两半 + 回答半程
// ============================================================

test.describe('主管首页 · 常见问题（浏览器级）', () => {
  test('点击后问题被自动发出, 且真的得到回答（假 LLM 回复可见）', async ({ page }) => {
    await gotoChief(page)

    const section = page.getByTestId('chief-suggestions-section')
    await expect(section).toBeVisible({ timeout: 20_000 })

    // .first() 理由: 建议词是数据驱动集合, 取任意一条代表"可点且带问题"即可
    // —— 集合没有业务排序契约, 不该写死第 N 条的文案（shell.spec 同款）。
    const first = section.locator('[data-testid^="chief-suggestion-"]').first()

    // ⭐⭐ 取文案必须在点击之前（8-W 教训）: 点击后视图切到 chat,
    //   主管首页被卸载, 卡片不再是渲染态 —— 此时读 innerText 只会得到空串。
    //   expect.poll 是**会重试**的读: 建议词渲染是异步的。
    let label = ''
    await expect
      .poll(
        async () => {
          label = ((await first.innerText()) ?? '').trim()
          return label
        },
        { timeout: 20_000 },
      )
      .not.toBe('')

    await first.click()

    // 前半: 视图切到主管对话, 问题落在**用户气泡**里（直接发出去, 不在输入框）
    const input = page.getByPlaceholder('输入您的问题...')
    await expect(input).toBeVisible({ timeout: 20_000 })
    // .first() 理由: 会话流水里气泡不止一个节点（含渲染容器）, 取首个匹配
    const userBubble = page.locator('.ant-bubble-content', { hasText: label }).first()
    await expect(userBubble).toBeVisible({ timeout: 30_000 })

    // 后半（本文件新增的覆盖面）: 助手侧真的有回应。
    // 离线确定性产物有两种**都诚实**的形态（取决于该问题是否命中检索证据）:
    //   a) 假 LLM 回声 —— 未被安全层升级时（chat.spec 同款断言）
    //   b) 转人工转交卡片 —— 回声无 [n] 引用而证据存在 ⇒ safety 按设计转人工
    //     （chat.spec.ts「转人工时按设计渲染转交卡片」注释同款; 卡片文案
    //      先"正在为您转接"2.4s 后转"已转接", 正则两者都收）
    const echo = page.getByText(/（假 LLM）已收到/)
    const handoff = page.getByText(/已转接至人工坐席|正在为您转接人工坐席/)
    await expect(echo.or(handoff)).toBeVisible({ timeout: 60_000 })
  })
})

// ============================================================
// 四、团队速览: 成员卡直达工作台（不写死员工）
// ============================================================

test.describe('主管首页 · 团队速览（浏览器级）', () => {
  test('成员卡点击 → 落到**那名员工**的工作台', async ({ page }) => {
    await gotoChief(page)

    const team = page.getByTestId('chief-team-section')
    await expect(team).toBeVisible({ timeout: 20_000 })
    const firstCard = team.locator('[data-testid^="chief-member-"]').first()

    // 读显示名必须在点击之前（同 8-W: 点击后 chief-home 被卸载）。
    // 卡片第一行 = display_name（ChiefHome 的渲染顺序: 头像 → 名字 → 职责）。
    let memberName = ''
    await expect
      .poll(
        async () => {
          memberName = (((await firstCard.innerText()) ?? '').split('\n')[0] ?? '').trim()
          return memberName
        },
        { timeout: 20_000 },
      )
      .not.toBe('')

    await firstCard.click()

    // 工作台标志性元素 = 三个 tab 的第一个「对话」（workspace.spec 同款）
    await expect(page.getByRole('tab', { name: '对话' })).toBeVisible({ timeout: 30_000 })
    // 落地的是**那名员工**的工作台, 不是随便某个
    await expect(page.locator('body')).toContainText(memberName)
  })
})

// ============================================================
// 五、快捷入口: 三路各自真的落到目标视图
// ============================================================

test.describe('主管首页 · 快捷入口（浏览器级）', () => {
  test('「任务台」→ 编排页的任务台页签', async ({ page }) => {
    await gotoChief(page)
    await page.getByTestId('chief-quicklink-tasks').click()
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 30_000 })
  })

  test('「审批中心」→ 审批中心页签', async ({ page }) => {
    await gotoChief(page)
    await page.getByTestId('chief-quicklink-approvals').click()
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 30_000 })
  })

  test('「虚拟办公室」→ 办公室场景画布', async ({ page }) => {
    await gotoChief(page)
    await page.getByTestId('chief-quicklink-office').click()
    await expect(page.getByTestId('office-page')).toBeVisible({ timeout: 30_000 })
  })
})

// ============================================================
// 六、名册降级诚实性（8-Y 的浏览器级验证）
// ============================================================

test.describe('主管首页 · 名册降级（浏览器级）', () => {
  test('接口挂了 → 团队区仍在且明说「取不到」+ 重试后恢复', async ({ page }) => {
    // 在导航**之前**挂路由: 首屏那次 GET /api/employees 必须落在失败窗口里。
    // 只拦列表接口（正则锚定结尾, 不会误伤 /api/employees/{id} 子路径）。
    await page.route(ROSTER_URL, (route) => route.abort())

    await page.goto('/')
    await gotoView(page, 'chief')

    // 8-Y 契约: 取不到 ⇒ 区块**仍在**, 但改说「取不到」—— 不是整块消失。
    const team = page.getByTestId('chief-team-section')
    await expect(team).toBeVisible({ timeout: 20_000 })

    const notice = team.getByTestId('fetch-notice')
    await expect(notice).toBeVisible({ timeout: 20_000 })
    // data-phase 是 FetchNotice 自带的守卫锚点: 必须是**错误**态
    // （不是 empty —— 「取不到」≠「没有」）
    await expect(notice).toHaveAttribute('data-phase', 'error')
    await expect(notice).toContainText('取不到')
    // 失败态不该混进任何成员卡（员工是真没到, 不是没渲染出来）
    await expect(team.locator('[data-testid^="chief-member-"]')).toHaveCount(0)

    // 解除拦截 → 点「重试」→ 成员卡恢复。
    // 左栏轮询间隔 30s（workforce.ts）, unroute 后立即点重试不会与自动恢复竞速。
    // ⚠️ antd 两字按钮的可访问名带空格（重 试）—— docs/e2e-testing.md §10 同款坑,
    //   正则 /重\s*试/ 兼容两种渲染。
    await page.unroute(ROSTER_URL)
    await team.getByRole('button', { name: /重\s*试/ }).click()
    await expect(team.locator('[data-testid^="chief-member-"]').first()).toBeVisible({
      timeout: 30_000,
    })
  })
})
