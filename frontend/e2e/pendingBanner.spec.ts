/**
 * ============================================================
 * pendingBanner.spec.ts — 挂起追问的横幅必须说真话, 而且跳得到（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份 (2026-10-30 批次 8-I):
 *   侧栏顶部横幅写「有 N 个对话在等你补充信息」⇒ 用户读作**全部**等他补充的对话。
 *   而 8-I 探针实测 (backend/tests/zzprobe_pending.py):
 *     · 挂起追问的会话**可能排在第一页之外**(列表按 updated_at DESC, 分页上限 50)
 *     · 第一页 50 行里 pending=True 的有 **0** 条
 *     · 响应顶层**没有任何** pending 聚合字段
 *   ⇒ 前端只数**已加载的那一页** ⇒ 横幅**整个不渲染**
 *   ⇒ 那条对话从此"半死不活" —— 而这个横幅存在的理由正是让它可见。
 *
 * ⭐⭐⭐ 本 spec 的夹具为什么这么重:
 *   夹具必须是**真的挂起态** —— 后端没有"设置挂起"的 REST 端点
 *   (pending_interrupt 由图在 interrupt() 上真挂起时置位) ⇒ 只能走**真实 HITL 链路**。
 *   ⚠️ 而 HITL 产生的那条会话是**最新的** ⇒ 一定在第一页里 ⇒ 碰不到它要守的性质。
 *   ⇒ 办法: 先用 HITL 造出挂起态, **再**造 60 条更新的会话 ⇒ 把它挤到第二页。
 *   ⇒ 这也是为什么两条用例**串行**跑(第二条要复用第一条造出来的挂起态)。
 *
 * ⚠️ 断言纪律:
 *   · 锚点用**产品自己**的那句提示(「请直接回复上述信息」) —— 不是业务文案;
 *   · 数字**不写死**: 基准是"后端 pending_count"与"翻完所有页数出来的挂起条数"
 *     (两个独立来源);
 *   · 夹具必须**收尾删掉** —— 挂起态会话会**劫持后面用例的提问**
 *     (见 hitl.spec.ts 的注释)。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule } from './nav'
import { apiGet, apiPost, apiDelete } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

/** 排障触发口令 —— 由假 LLM 侧交出(globalSetup → E2E_DIAG_TRIGGER), 这里不复制。 */
const DIAG_TRIGGER = process.env.E2E_DIAG_TRIGGER ?? ''

/** 前端收到 interrupt 事件时追加的那句提示 —— 只在**真走了 interrupt** 时出现。 */
const RESUME_HINT = /请直接回复上述信息/

/** 本 spec 造出来的会话 id —— 收尾时全删。 */
const createdConversations: string[] = []

interface ConversationRow {
  id: string
  title: string
  pending_interrupt?: boolean
}

/** 打开知识库模块 (会话列表在左栏「会话」分组里 = 对话管理)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoModule(page, 'knowledge')
  await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
}

/** 新建一个会话 (新建后自动切回默认主画布) 并等对话输入框就绪。 */
async function newConversation(page: Page): Promise<void> {
  await page.getByRole('button', { name: /新建会话/ }).click()
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
}

/** 发一条消息。 */
async function send(page: Page, text: string): Promise<void> {
  const input = page.getByPlaceholder('输入您的问题...')
  await input.fill(text)
  await input.press('Enter')
}

/** 按标题前缀找会话(标题 = 首条消息前 20 字, 自动命名规则)。 */
async function findConversation(
  request: APIRequestContext,
  titlePrefix: string,
): Promise<ConversationRow | undefined> {
  const data = await apiGet<{ conversations: ConversationRow[] }>(
    request,
    '/api/conversations?limit=200&offset=0',
  )
  return (data.conversations ?? []).find((c) => c.title?.startsWith(titlePrefix))
}

/**
 * ⭐ 翻完所有页, **独立**数出"挂起追问"的真实条数。
 *
 * 为什么不能直接用接口给的 `pending_count`:
 *   那样就成了"界面显示后端说它显示的那个数" ⇒ **断言自己** ⇒ 恒绿。
 */
async function countPendingAcrossPages(request: APIRequestContext): Promise<number> {
  const PAGE = 50
  let offset = 0
  let total = Number.POSITIVE_INFINITY
  let pending = 0
  while (offset < total) {
    const body = await apiGet<{ conversations: ConversationRow[]; total: number }>(
      request,
      `/api/conversations?limit=${PAGE}&offset=${offset}`,
    )
    total = body.total ?? 0
    const rows = body.conversations ?? []
    pending += rows.filter((c) => c.pending_interrupt).length
    if (rows.length === 0) break
    offset += rows.length
  }
  return pending
}

/** ⭐⭐⭐ 造夹具: 一条**真挂起**的会话 + 60 条**更新的**会话(把它挤到第一页之外)。 */
async function buildFixture(page: Page, request: APIRequestContext): Promise<string> {
  // ---------- 1. 走真实 HITL 链路, 造一条**真的挂起**的会话 ----------
  await openKnowledge(page)
  await newConversation(page)

  const question = `${DIAG_TRIGGER} 8-I 夹具: 服务启动报错 500，帮我排查`
  await send(page, question)
  await expect(
    page.getByText(RESUME_HINT).first(),
    '追问没出现 —— 造不出挂起态, 后面无从谈起',
  ).toBeVisible({ timeout: 180_000 })

  const titlePrefix = question.slice(0, 16)
  let conv = await findConversation(request, titlePrefix)
  for (let i = 0; i < 20 && !conv; i++) {
    await new Promise((r) => setTimeout(r, 1000))
    conv = await findConversation(request, titlePrefix)
  }
  expect(conv, '后端没有这条会话 —— 追问没有落库').toBeTruthy()
  createdConversations.push(conv!.id)

  // ---------- 2. 再造 60 条**更新的**会话 ⇒ 把挂起那条挤到第一页之外 ----------
  for (let i = 0; i < 60; i++) {
    const body = await apiPost<{ id: string }>(request, '/api/conversations', {
      title: `e2e-pending-filler-${i}-${Date.now()}`,
    })
    createdConversations.push(body.id)
  }

  return conv!.id
}

/** ⭐ 断言"挂起那条**确实不在第一页里**"(否则这条用例碰不到它要守的性质)。 */
async function assertPendingIsBeyondFirstPage(request: APIRequestContext, id: string): Promise<void> {
  const first = await apiGet<{ conversations: ConversationRow[] }>(
    request,
    '/api/conversations?limit=50&offset=0',
  )
  const inFirstPage = (first.conversations ?? []).some((c) => c.id === id)
  expect(
    inFirstPage,
    '前置校验失败 —— 挂起那条还在第一页里 ⇒ 用例碰不到"分页外也要报"这个性质',
  ).toBe(false)
}

test.describe.serial('挂起追问的横幅 · 必须说真话（浏览器级）', () => {
  test.afterAll(async ({ request }) => {
    // ⭐⭐ **收尾**: 挂起态会话会**劫持后面用例的提问**(见 hitl.spec.ts 的注释)
    //   ⇒ 必须删掉; 60 条填充会话同理(否则同分片后面的用例会看到多出来的会话)。
    for (const id of createdConversations.splice(0)) {
      const ok = await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      if (!ok) console.warn(`[pendingBanner] 删会话 ${id} 失败`)
    }
  })

  test('⭐⭐⭐ 挂起会话排在**第一页之外**时, 横幅**仍然出现**且写的是真实条数', async ({
    page,
    request,
  }) => {
    const pendingId = await buildFixture(page, request)
    await assertPendingIsBeyondFirstPage(request, pendingId)

    // ---------- 刷新: 让左栏重新拉第一页 ----------
    await openKnowledge(page)

    // ---------- 两个独立来源 ----------
    const truePending = await countPendingAcrossPages(request)
    const banner = page.getByTestId('conversation-pending-banner')
    await expect(
      banner,
      '挂起会话排在第一页之外时, 横幅整个不出现了 —— 用户不知道有对话在等他',
    ).toBeVisible({ timeout: 20_000 })

    // ⭐⭐ 8-W: 横幅里的条数是**异步到位**的 (会话列表回来之后才写进去) ——
    //   读一次就判会拿到还没填的壳 ⇒ 假红。⇒ 用会重试的 poll。
    let shown = -1
    await expect
      .poll(
        async () => {
          const text = (await banner.innerText()) || ''
          const n = Number(text.match(/(\d+)/)?.[1])
          shown = Number.isNaN(n) ? -1 : n
          return shown
        },
        { timeout: 20_000, message: '横幅里一直没解析出条数' },
      )
      .toBe(truePending)
  })

  test('⭐⭐⭐ 点「去补充」能**跳到**那条会话(正文不是空白)', async ({ page, request }) => {
    // 复用上一条用例造出来的挂起态(它在后端, 跨用例还在)
    const pending = await countPendingAcrossPages(request)
    expect(pending, '前置校验失败 —— 没有挂起会话, 这条用例无从谈起').toBeGreaterThan(0)

    await openKnowledge(page)
    const banner = page.getByTestId('conversation-pending-banner')
    await expect(banner, '横幅没出现 —— 跳不过去').toBeVisible({ timeout: 20_000 })

    // ---------- 点「去补充」 ----------
    await banner.click()

    // ⭐⭐⭐ 关键断言: 跳过去**必须有内容** ——
    //   目标会话不在已加载的列表里 ⇒ 若前端不补行, fetchMessages 会 early-return
    //   ⇒ activeMessages 找不到那行 ⇒ ChatWindow 渲染**空数组** ⇒ **一片空白**。
    //
    //   ⚠️⚠️ 锚点为什么**不是**「请直接回复上述信息」:
    //   那句是前端在**实时 interrupt 事件**里追加到内存的
    //   (stores/chat.ts:266 `appendToLastMessage`), **不落库**
    //   ⇒ 事后把会话的历史**加载**出来时, 那句话**本来就不在**
    //   ⇒ 用它当锚点 = 断言一个**只存在于实时流里**的东西 ⇒ 永远红。
    //   (本轮实测踩到了: 第一版锚点用它 ⇒ 红了 ⇒ 探针看页面快照才发现
    //     横幅、补行、列表全都对, 只有这个锚点选错了。)
    //
    //   ⇒ 改用两个**落库/渲染后**的锚点:
    //   ① 空态必须**看不见**(chat-empty-welcome 只在 messages.length === 0 时渲染);
    //   ② 我**自己发的那条提问**必须以气泡出现 ⇒ 正文真的载入了。
    await expect(
      page.getByTestId('chat-empty-welcome'),
      '跳过去是**空白**(渲染的是空态) —— 目标会话没被载入(没补行 / 正文没拉)',
    ).toBeHidden({ timeout: 60_000 })

    await expect(
      page.locator('.ant-bubble-content').filter({ hasText: '8-I 夹具' }).first(),
      '跳过去看不到我发的那条提问 ⇒ 正文没载入 ⇒ 等于空白',
    ).toBeVisible({ timeout: 60_000 })
  })
})
