/**
 * ============================================================
 * hitl.spec.ts — HITL 诊断追问：挂起 → 追问上屏 → 用户回复 → 图恢复
 * ============================================================
 *
 * 为什么要有这一份:
 *   **真 human-in-the-loop** 是本项目的招牌能力(诊断门 interrupt() 挂图 →
 *   SSE 下发追问 → 用户回复 → Command(resume=...) 恢复 → 带补充信息重诊断),
 *   但改动之前它在浏览器层是**零覆盖**的。
 *
 *   ⭐⭐ 而"零覆盖"的根因**不是没人写测试**, 是**结构性不可达**:
 *   假 LLM 的意图剧本**无条件**判成 knowledge ⇒ 诊断分支永远进不去 ⇒
 *   interrupt() 这条路在浏览器里**根本走不到**。
 *   ⇒ 修法不是"在用例里绕过图", 是**给假 LLM 加一条条件剧本**
 *     (按提问内容分流意图), 让这条链路**真的能被走到**。
 *
 *   ⚠️ 这条链路**不依赖检索**: 降级档下检索必然落空 → 正是诊断模式的前置条件
 *     ⇒ 这份用例在本机(读不出 bge-m3 权重)也能真跑, 不需要挂模型。
 *
 * ⭐⭐⭐ 2026-12-08(切片 4 · 4-11)摘掉两条**随旧编排退役**的用例:
 *   ① 「弱证据态: 追问正文必须含『语义检索不可用』」
 *   ② 「反证: 健康态的回答里不许出现『语义检索不可用』」(连同它那个 describe)
 *   理由(不是"懒得改", 是**被守的契约已经不存在**):
 *     这两条守的是**旧诊断链**的「检索证据态注入点」——
 *     请求头 `X-E2E-Retrieval-Evidence` + `[KB_UNRELIABLE]` 标记 +
 *     `app/agents/retrieval_truth.py` —— 那一整套**随切片 1 一起退役**
 *     (实测: 后端已搜不到 `KB_UNRELIABLE` / `retrieval_truth` / 那个请求头)。
 *     ⇒ 浏览器级继续按老契约断言 = 断言一个**不存在的产品**。
 *   ⇒ 这条性质现在住在哪里(不许丢):
 *     「检索失败 ≠ 未命中」「降级要说真话」由**后端守卫**守着:
 *       `backend/tests/agents/test_diagnostic_tool_error_distinguishable.py`
 *         (F1~F4: `[检索错误]` vs `[KB_EMPTY]` vs `[降级] 检索路径不可用`)
 *       `backend/tests/agents/test_no_result_degraded_notice.py`
 *       `backend/tests/kernel/test_kernel_degradation_sidecar.py`
 *     ⇒ **守卫随功能同生共死**: 旧链的浏览器级守卫随旧链退场,
 *       新性质由**新层**的守卫负责(不在浏览器层重复守一遍)。
 *
 * ⭐ 断言纪律:
 *   · 追问的锚点是**产品自己写的那句提示**(前端收到 interrupt 事件时追加的
 *     "> 请直接回复上述信息，我将继续诊断。") —— 不是某句业务文案,
 *     也不是"有文本就行"(错误提示也能满足"有文本")。
 *   · 落库用**两个独立来源**交叉核对: 界面上的气泡 ↔ /api/conversations/{id}。
 *   · 口令由**假 LLM 侧**交出(globalSetup → E2E_DIAG_TRIGGER), 用例里**不复制**。
 *   · 弱证据文案只钉**稳定锚点**「语义检索不可用」, 不钉整段 ——
 *     契约是"半残时必须说真话", 不是"必须一字不差地这样说"。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView, openSettings } from './nav'
import { apiGet, apiDelete } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

/**
 * ⭐ 排障触发口令 —— **不在这里写死**。
 *   它是假 LLM 侧条件剧本的匹配键; 两边各写一份就是第二真相源,
 *   改一边就静默失配(症状: 追问永远不出现, 极像产品缺陷)。
 */
const DIAG_TRIGGER = process.env.E2E_DIAG_TRIGGER ?? ''

/**
 * 前端收到 `interrupt` 事件时追加到助手气泡的那句提示。
 * ⭐ 用它当锚点, 因为它是**产品自己的**"我在等你补充"标记:
 *   错误提示/兜底文案都不含它 ⇒ 命中即证明走的是 interrupt 这条路。
 */
const RESUME_HINT = /请直接回复上述信息/

interface ConversationItem {
  id: string
  title: string
  message_count?: number
  /**
   * ⭐ D-8: 后端给每条会话带的「挂起追问」标记。
   *   它是前端"不自动选中这条会话"的**唯一依据**。
   */
  pending_interrupt?: boolean
}
interface MessageItem {
  role: string
  content: string
}

/** 打开对话画布并等输入框就绪。 */
async function openChat(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoView(page, 'chat')
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
}

/**
 * ⭐⭐ **必须新建会话** —— 否则会踩到上一条用例留下的**挂起态**。
 *
 *   图在 interrupt 上是**真挂起**(状态在 checkpointer 里, thread_id=conversation_id),
 *   而"新建会话"之前的那个会话 id 是**前端记住的**(刷新也还在) ⇒
 *   第二条用例的提问会被送进那个**还挂着**的会话 ⇒
 *   后端检测到 pending interrupt ⇒ 走 `Command(resume=...)` ⇒
 *   **新提问被当成"对旧追问的回复"** ⇒ 不会产生新的追问。
 *   症状: 用例 2 的"追问没出现", 而后端日志里却在跑诊断 ——
 *   极具误导性(看起来像"恢复功能坏了")。
 */
async function newConversation(page: Page): Promise<void> {
  // ⭐ 2026-12-15: 会话列表搬进设置页 ⇒ 先进设置页点「新建会话」,
  //   新建后 onOpened 会切回标准 RAG 知识库画布。
  await openSettings(page)
  await page.getByRole('button', { name: /新建会话/ }).click()
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
}

/** 发一条消息。 */
async function send(page: Page, text: string): Promise<void> {
  const input = page.getByPlaceholder('输入您的问题...')
  await input.fill(text)
  await input.press('Enter')
}

/** 助手气泡的文本们(按出现顺序)。 */
async function assistantBubbles(page: Page): Promise<string[]> {
  return page
    .locator('.ant-bubble-content')
    .evaluateAll((els) => els.map((e) => ((e as HTMLElement).innerText || '').trim()))
    .catch(() => [] as string[])
}

/** 找到"标题等于提问前缀"的那条会话(自动命名 = 首条消息前 20 字)。 */
async function findConversation(
  request: APIRequestContext,
  titlePrefix: string,
): Promise<ConversationItem | undefined> {
  const data = await apiGet<{ conversations: ConversationItem[] }>(
    request,
    '/api/conversations?limit=50&offset=0',
  )
  return (data.conversations ?? []).find((c) => c.title.startsWith(titlePrefix))
}

/**
 * 当前可见的会话 id 集合(用于"这条用例新建了哪些会话"的**差集**)。
 *
 * ⭐ 为什么用 id 差集而不是按标题找:
 *   标题依赖"自动命名 + flushPendingTitle"两件事都跑过, 万一其中一个没成,
 *   按标题就找不回来 ⇒ 残留一条空会话给后面的用例(见 afterEach 的注释)。
 */
async function conversationIds(request: APIRequestContext): Promise<Set<string>> {
  const data = await apiGet<{ conversations: ConversationItem[] }>(
    request,
    '/api/conversations?limit=200&offset=0',
  )
  return new Set((data.conversations ?? []).map((c) => c.id))
}

test.beforeAll(() => {
  expect(
    DIAG_TRIGGER,
    'E2E_DIAG_TRIGGER 没拿到 —— 假 LLM 侧没交出口令, 排障分支永远进不去, 追问也永远不会出现',
  ).toBeTruthy()
})


/**
 * 本 spec 建出来的会话 id —— 收尾时要删掉(见 afterEach 的说明)。
 */
const createdConversations: string[] = []

test.afterEach(async ({ request }) => {
  // ⭐⭐ **收尾: 把本 spec 建出来的会话删掉** ——
  //   第一条用例的会话**故意留在挂起态**(那正是它要断言的: 图真的挂着),
  //   而"挂起态会话"会**劫持后面用例的提问**:
  //     · 前端加载后会把**最近更新**的那条会话自动选为当前会话
  //       (stores/conversation.ts: activeConversationId = incoming[0]?.id)
  //     · 下一个用例(实测: 紧跟其后的 identity.spec.ts)在工作台里发消息时,
  //       消息被送进那条**还挂着**的会话
  //     · 后端检测到 pending interrupt ⇒ 走 `Command(resume=...)`
  //       ⇒ **新提问被当成"对旧追问的回复"** ⇒ 不派单 ⇒ 没有 employee 事件
  //   实测: `hitl.spec.ts` 后面紧跟 `identity.spec.ts` ⇒ identity 必红
  //   (症状: "受理条没出现", 极像产品缺陷, 实际是上一条用例的残留)。
  //   ⇒ 纪律: **测试不许给后面的用例留残留**
  //   (同批次 8-D "探针文档必须由收尾用例删掉" —— 否则它永远留在共享 Milvus/Neo4j 里)。
  for (const id of createdConversations.splice(0)) {
    const ok = await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
    if (!ok) console.warn(`[hitl] 删会话 ${id} 失败 —— 它可能还会劫持后面的用例`)
  }
})

test.describe('HITL · 诊断追问（浏览器级）', () => {
  test('⭐⭐ 排障提问 → 图真的挂起, 追问真的上屏(且真的落库)', async ({ page, request }) => {
    await openChat(page)
    await newConversation(page)

    // 提问里带口令 ⇒ 假 LLM 把意图判成 troubleshoot ⇒ 进诊断分支
    const question = `${DIAG_TRIGGER} 服务启动报错 500，帮我排查`
    await send(page, question)

    // ⭐ 锚点是产品自己那句"我在等你补充"的提示 —— 错误提示不含它
    await expect(
      page.getByText(RESUME_HINT).first(),
      '排障提问后没有出现"请直接回复上述信息" —— 图没有挂起, 或 interrupt 事件没下发',
    ).toBeVisible({ timeout: 180_000 })

    // ---------- 交叉核对: 界面 vs 后端 ----------
    // 标题 = 首条消息前 20 字(自动命名规则), 不写死具体文案
    // ⚠️ 取 16 字而不是更短: 两条用例的提问前 10 字相同(都是口令前缀),
    //   用短前缀会把**上一条用例的会话**认成自己的 —— 断言就落到了错的对象上。
    const titlePrefix = question.slice(0, 16)
    let conv = await findConversation(request, titlePrefix)
    // ⭐ 会话行可能比界面慢一拍(异步落库) ⇒ 轮询等它出现
    for (let i = 0; i < 20 && !conv; i++) {
      await new Promise((r) => setTimeout(r, 1000))
      conv = await findConversation(request, titlePrefix)
    }
    expect(conv, '后端没有这条会话 —— 追问没有落库').toBeTruthy()
    // ⭐ 记下来, 收尾时删掉(挂起态会话会劫持后面的用例 —— 见 afterEach)
    createdConversations.push(conv!.id)

    const detail = await apiGet<{ messages: MessageItem[] }>(
      request,
      `/api/conversations/${encodeURIComponent(conv!.id)}`,
    )
    const assistantMsgs = (detail.messages ?? []).filter((m) => m.role === 'assistant')
    expect(
      assistantMsgs.length,
      '后端没有 assistant 消息 —— 追问没被持久化(刷新后历史就不完整了)',
    ).toBeGreaterThan(0)

    // ⭐ 追问内容必须真的落在库里(不只是界面上飘过)
    const persisted = assistantMsgs.map((m) => m.content).join('\n')
    expect(persisted.length, '落库的 assistant 消息是空的').toBeGreaterThan(0)
  })

  test('⭐ 用户回复补充信息 → 图真的恢复(拿到第二轮回答, 不是卡死)', async ({ page, request }) => {
    await openChat(page)
    // ⭐ 必须新建会话: 上一条用例的会话**还挂起在 interrupt 上**(见 newConversation 注释)
    await newConversation(page)

    const question = `${DIAG_TRIGGER} 另一个报错 502，帮我排查`
    await send(page, question)

    // 等追问上屏
    await expect(page.getByText(RESUME_HINT).first(), '追问没出现, 后续无从谈起').toBeVisible({
      timeout: 180_000,
    })

    // ⭐ 记下这条会话 id, 收尾删掉。
    //   ⚠️ 它**回复完仍然是挂起态**: 假 LLM 的诊断剧本每次都回"在等你补充",
    //   ⇒ 图又挂回去了 ⇒ 一样会劫持后面的用例 ⇒ 同样必须删。
    const titlePrefix = question.slice(0, 16)
    let conv = await findConversation(request, titlePrefix)
    for (let i = 0; i < 20 && !conv; i++) {
      await new Promise((r) => setTimeout(r, 1000))
      conv = await findConversation(request, titlePrefix)
    }
    if (conv) createdConversations.push(conv.id)

    const before = (await assistantBubbles(page)).length

    // ---------- 用户直接回复(前端不需要特殊操作, 后端检测到挂起态就走 resume) ----------
    await send(page, '补充: 日志里是 NullPointerException, 发生在 ApiDt.java:390')

    // ⭐ 判据是"**多了一个**助手气泡" —— 不是"有内容"(追问本身就有内容)
    await expect
      .poll(
        async () => (await assistantBubbles(page)).length,
        {
          timeout: 180_000,
          intervals: [2000],
          message: '用户回复后没有新的回答 —— 图没有恢复(卡在挂起态)',
        },
      )
      .toBeGreaterThan(before)
  })

  /**
   * ⭐⭐⭐ D-8: 挂起中的会话被**自动选中** ⇒ 用户在别处问的任何问题都被吞掉
   * ============================================================
   *
   * 背景 (8-E 浏览器级实测, 非推演):
   *   后端 HITL 语义是「pending ⇒ 下一条消息走 Command(resume)」——
   *   发到**这条会话**的下一条消息会被当成"对追问的补充信息"。
   *   前端加载列表后自动选 `incoming[0]`(最近更新的) ⇒ 而挂起会话**正是**
   *   最近更新的那条 ⇒ 刷新后落进那条会话 ⇒ 之后任何上下文里的提问
   *   都会被吞成旧追问的回复。
   *
   * 本用例走完整链路:
   *   造挂起态 → 后端必须把标记暴露出来 → 刷新 →
   *   ① 挂起的那条**不是**当前会话(它的追问不在屏幕上)
   *   ② 新问的问题走**普通问答**(不产生"我在等你补充")
   *
   * ⭐ 断言锚点用的是产品自己的那句提示(与上面两条用例同一个):
   *   它只会在**真走了 interrupt 这条路**时出现 ⇒
   *   "刷新后它没出现" = 新提问没被当成对旧追问的回复 = 没被吞。
   */
  test('⭐⭐⭐ 刷新后挂起中的会话不被自动选中 ⇒ 新问的问题不会被吞 (D-8)', async ({
    page,
    request,
  }) => {
    await openChat(page)
    await newConversation(page)

    const question = `${DIAG_TRIGGER} 第三个报错 503，帮我排查`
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

    // ---------- 后端契约: 列表把"挂起"标出来了 ----------
    // ⚠️ 这一步是**两个独立来源**的其中一半(界面 ↔ 后端 API);
    //   前端那条(提示条可见)在下面断言。
    await expect
      .poll(
        async () => {
          const data = await apiGet<{
            conversations: Array<ConversationItem>
          }>(request, '/api/conversations?limit=50&offset=0')
          const row = (data.conversations ?? []).find((c) => c.id === conv!.id)
          return row?.pending_interrupt
        },
        {
          timeout: 30_000,
          intervals: [1000],
          message: '后端列表没有把这条会话标成挂起态 ⇒ 前端无从避开它 ⇒ D-8 复发',
        },
      )
      .toBe(true)

    // ---------- 刷新 ----------
    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })

    // ⭐ 2026-12-15: 侧栏搬进设置页 ⇒ 先去设置页核对挂起提示条
    await openSettings(page)
    // 提示条: 前端知道"有一个对话在等你补充信息"
    await expect(
      page.getByTestId('conversation-pending-banner'),
      '设置页侧栏没有提示"有对话在等你补充信息" ⇒ 用户根本不知道有这么一条',
    ).toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 回标准 RAG 知识库画布: 挂起的那条**没有被自动选中**
    //   ⇒ 它的追问不在屏幕上(选中才会显示)
    await page.getByTestId('rail-view-chat').click()
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    await expect(
      page.getByText(RESUME_HINT),
      '刷新后挂起中的会话被自动选中了 ⇒ 用户在别处问的任何问题都会被吞成旧追问的回复 (D-8)',
    ).toHaveCount(0)

    // ---------- 效果: 新问题走普通问答, 没被吞 ----------
    const before = (await assistantBubbles(page)).length
    await send(page, '报销流程怎么走?')
    await expect
      .poll(
        async () => (await assistantBubbles(page)).length,
        {
          timeout: 180_000,
          intervals: [2000],
          message: '刷新后发出去的新问题没有产生任何回答',
        },
      )
      .toBeGreaterThan(before)

    // ⭐ 仍然没有"我在等你补充" ⇒ 这条消息**没有**被当成对旧追问的回复
    await expect(
      page.getByText(RESUME_HINT),
      '新提问被当成"对旧追问的回复"了 ⇒ 问题被吞 (D-8 未修好)',
    ).toHaveCount(0)
  })
})
