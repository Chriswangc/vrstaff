/**
 * ============================================================
 * chatDegraded.spec.ts — 对话链路的**降级档**（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   检索类用例整组按 `E2E_RETRIEVAL_AVAILABLE` skip —— 本机读不出 bge-m3
 *   权重, 于是 chat.spec.ts 的 4 条**一条都不跑**。
 *   ⇒ 结果是: 这台机器上, "用户提问 → 收到回答 → 会话落库"这条**产品主线**
 *     处于**零浏览器级覆盖**状态。
 *
 *   而降级档恰恰是最该测的: 向量路全断时, 产品必须**仍然给得出回答**
 *   (BM25 + 图谱 + MCP 扩展源仍在), 而不是白屏、空气泡或永远转圈。
 *
 * ⚠️ 时间预算: 降级档下回答要 **~46 秒**才到 (实测 2026-10-29):
 *   MCP 扩展源要逐个起 stdio 子进程探测工具(6 个 server × ~5s),
 *   嵌入模型加载要等超时。⇒ 预算给到 180s, 且**只断言最终态**,
 *   不去断言"第几秒出答案"(那是时序事实, 会 flaky)。
 *
 * ⭐⭐ 这份用例同时是 D-2 的**浏览器级证据**:
 *   「首条消息自动命名」必须**真的落库** ——
 *   修之前: 界面上显示首条消息前 20 字, 后端存的却是"新对话", 刷新后打回原形。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { openSettings } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

interface ConversationItem {
  id: string
  title: string
  message_count?: number
  owner_id?: string
}

async function apiConversations(request: APIRequestContext): Promise<ConversationItem[]> {
  const data = await apiGet<{ conversations: ConversationItem[] }>(
    request,
    '/api/conversations?limit=50&offset=0',
  )
  return data.conversations ?? []
}

test.describe('对话链路 · 降级档（浏览器级）', () => {
  test('⭐⭐ 向量路不可用时: 提问仍然得到回答, 且会话真的落库', async ({ page, request }) => {
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    // ⭐ 2026-12-15: 会话列表搬进设置页 ⇒ 先进设置页看列表并新建会话
    await openSettings(page)
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })

    // ---------- 1. 新建会话 ----------
    // ⭐⭐ 不写死"侧栏总共 1 个会话": 那个数取决于**别的用例**在同一个隔离后端里
    //   留下了什么(本批把 chat.spec.ts 的"链路档"用例从整组 skip 放开了 ⇒
    //   它们也会建会话 ⇒ 绝对数量必然漂)。
    //   ⇒ 断言**相对量**: 点完"新建会话"比之前**多且只多一条**。
    //   (与 conversations.spec.ts 用的是同一套写法)
    const beforeCount = await page.locator('.ant-conversations-item').count()
    await page.getByRole('button', { name: /新建会话/ }).click()
    // ⭐ 新建后 onOpened 切回标准 RAG 知识库画布 (对话输入框就绪)
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    await openSettings(page)
    await expect(page.locator('.ant-conversations-item')).toHaveCount(beforeCount + 1, { timeout: 20_000 })
    // 回对话画布继续提问
    await page.getByTestId('rail-view-chat').click()
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })

    // ---------- 2. 提问 ----------
    // ⭐ 标记放在**开头**: 自动命名取"首条消息前 20 字"(stores/conversation.ts),
    //   标记在开头 ⇒ 标题里必含它 ⇒ 能用它**精确认出自己那条会话**,
    //   不依赖"它是列表里的第几个"(列表里还有别的用例留下的会话)。
    //   base36 短标记: 长数字串会被界面脱敏(正文脱敏、侧栏标题不脱敏),
    //   用 base36 既唯一又不会被脱敏打断。
    const marker = `E2EDG${Date.now().toString(36)}`
    const question = `${marker} 降级探针：请说明报销流程`
    const input = page.locator('textarea').first()
    await expect(input).toBeVisible({ timeout: 20_000 })
    await input.fill(question)
    await input.press('Enter')

    // ---------- 3. 等回答真的到 (最多 180s) ----------
    // ⚠️ 判据是"助手气泡**有内容**", 不是"气泡出现了" ——
    //   降级档最典型的坏形态就是**空气泡**(占位在, 内容空),
    //   那样用户看到的是"我问了一句, 它啥也没说"。
    await expect
      .poll(
        async () => {
          const bubbles = await page
            .locator('.ant-bubble-content')
            .evaluateAll((els) =>
              els.map((e) => ((e as HTMLElement).innerText || '').trim()),
            )
            .catch(() => [] as string[])
          return (bubbles[bubbles.length - 1] ?? '').length
        },
        {
          timeout: 180_000,
          intervals: [2000],
          message: '180 秒内没有拿到任何回答(降级档下必须仍然给得出回答)',
        },
      )
      .toBeGreaterThan(0)

    // ---------- 4. 会话真的落库 ----------
    const me = await currentUserId(page)
    const server = await apiConversations(request)
    const mine = server.filter((c) => c.owner_id === me)
    // ⭐ 精确认出**自己这条**(标题含标记), 而不是"列表里的第一条" ——
    //   同一个隔离后端里还留着别的用例建的会话, 取第一个会取到别人的。
    const conv = mine.find((c) => (c.title ?? '').includes(marker))
    expect(conv, '后端没有这条会话 —— 对话没落库').toBeTruthy()
    // ⭐ 用户问 + 助手答 = 2 条
    expect(conv!.message_count, '落库的消息数不对(用户问 + 助手答 应该是 2)').toBe(2)

    // ---------- 5. ⭐⭐ 自动命名真的落库了 (D-2 的浏览器级证据) ----------
    // ⭐ 2026-12-15: 会话列表在设置页里 ⇒ 进设置页核对标题
    await openSettings(page)
    const railItem = page.locator('.ant-conversations-item').filter({ hasText: marker }).first()
    await expect(railItem, '左栏找不到本次提问对应的会话项').toBeVisible({ timeout: 20_000 })
    // ⭐⭐ 8-W: 左栏里的标题是**自动命名落库后**才写进去的 ——
    //   读一次就判会拿到占位名("新对话")⇒ 假红。⇒ 用会重试的 poll。
    let railTitle = ''
    await expect
      .poll(
        async () => {
          railTitle = ((await railItem.innerText()) || '').split('\n')[0]
          return railTitle
        },
        { timeout: 20_000, message: '左栏一直只有占位名(自动命名没落到界面上)' },
      )
      .not.toBe('')
    expect(
      conv!.title,
      `界面上的标题("${railTitle}")与后端存的标题("${conv!.title}")不一致 —— 刷新后名字会变`,
    ).toBe(railTitle)
    expect(conv!.title, '后端存的还是占位名"新对话" —— 自动命名没落库').not.toBe('新对话')

    // ---------- 6. 刷新后还在, 标题也没丢 ----------
    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await openSettings(page)
    await expect(page.locator('.ant-conversations-item').filter({ hasText: railTitle }).first()).toBeVisible({
      timeout: 20_000,
    })
  })
})

/** 当前登录用户的 id (从 localStorage 里那份用户信息取)。 */
async function currentUserId(page: Page): Promise<string> {
  return page.evaluate(
    () => JSON.parse(localStorage.getItem('vrstaff_user') || '{}').id as string,
  )
}
