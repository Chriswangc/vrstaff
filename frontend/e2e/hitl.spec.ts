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
 * ⭐⭐ 2026-11-23 新增两条(把「绿得不够硬」变成「语义稳定绿」):
 *   ① 「弱证据态: 追问正文必须含『语义检索不可用』」——
 *      后端在检索**半残**(语义向量路故障 + 只剩关键词路命中)时会改走取证追问,
 *      并把"检索半残"说给用户听; 这句文案此前**只有后端守卫测试**覆盖,
 *      浏览器级没人钉 ⇒ 文案被改坏/被删, e2e 不会红。
 *      ⇒ 本文件的夹具把检索推到「半残」态(关键词路复活), 并用
 *        假 LLM 收到的 `[KB_UNRELIABLE]` 标记**先验**这条分支真被走到了。
 *   ② 「反证: 健康态的回答里不许出现『语义检索不可用』」——
 *      防"在所有答案上撒怀疑"。隔离 E2E 后端不挂嵌入模型 ⇒ 检索健康态
 *      在本机造不出来 ⇒ 浏览器层能确定执行的是"前端不许自己加这句"。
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
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule } from './nav'
import { apiGet, apiDelete, uploadProbeDocument, deleteProbeDocument } from './api'
import { FAKE_LLM_STATS_PATH } from './globalSetup'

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

/**
 * ⭐⭐⭐ 弱证据说明文案的稳定锚点 (2026-11-23 加)
 *
 * 后端 `app/agents/retrieval_truth.py::retrieval_unreliable_notice` 在
 * 「语义向量路故障 + 只剩关键词路命中」(检索**半残**)时给用户加一句:
 *   「（提示：本次语义检索不可用，以上内容仅来自关键词匹配，未经过相关性校验……）」
 *
 * ⚠️ 只钉「语义检索不可用」这一小段, **不钉整段**:
 *   契约是「半残时必须说真话」, 不是「必须一字不差地这样说」——
 *   整段钉死 ⇒ 后端改个措辞就假红, 而产品行为其实没坏。
 *
 * ⚠️ 这句话**只能**来自后端: 前端自己加 = 在所有答案上撒怀疑
 *   (后端 retrieval_truth.py 的原话: 「在所有答案上撒怀疑, 等于把真降级也淹没了」)。
 *   ⇒ 反证用例钉的就是这一条。
 */
const WEAK_EVIDENCE_NOTICE = /语义检索不可用/

/**
 * ⭐⭐ 后端 `search_kb_tool` 返回值里的**弱证据标记**字面量。
 *
 * ⚠️ 为什么这里也有一份(第三份?): 假 LLM 不能 import 产品模块
 *   (它自己必须在任何后端环境里起得来) ⇒ 它抄了一份; 本文件这一份用来
 *   **直接对后端源码**。⇒ 三份的关系由两条断言钉住:
 *   ① `assertBackendMarkerUnchanged()`: 本文件这份 == 后端源码那份;
 *   ② 计数 > 0: 假 LLM 那份能在**后端真实返回值**里认出标记
 *      (认不出就恒为 0) ⇒ 假 LLM 那份 == 后端那份。
 *   ⇒ 任何一份漂了, 上面两条里至少一条会红。
 */
const KB_UNRELIABLE_MARKER = '[KB_UNRELIABLE]'

/**
 * ⭐ 守卫: 后端源码里那个标记字面量必须还在(见上面 KB_UNRELIABLE_MARKER 的说明)。
 */
function assertBackendMarkerUnchanged(): void {
  const backendSrc = resolve(
    fileURLToPath(new URL('.', import.meta.url)),
    '..',
    '..',
    'backend',
    'app',
    'agents',
    'diagnostic_tools.py',
  )
  expect(
    existsSync(backendSrc),
    `找不到后端源码 ${backendSrc} —— 这条用例的前提不成立`,
  ).toBe(true)
  expect(
    readFileSync(backendSrc, 'utf-8').includes(KB_UNRELIABLE_MARKER),
    '后端 diagnostic_tools.py 里已经没有 [KB_UNRELIABLE] 标记了 ⇒ 假 LLM 抄的那份已过期 ' +
      '(症状: 计数恒为 0, 看起来像"那条分支没被走到", 真因是抄的那份过期了)',
  ).toBe(true)
}

/**
 * ⭐⭐ 假 LLM 的统计文件里有哪些字段 (证据来源)。
 *
 * 为什么读它而不是读后端日志:
 *   `KB_UNRELIABLE` 是后端 `search_kb_tool` **返回值**里的字面量,
 *   后端自己**从不打印**它(实测 `grep KB_UNRELIABLE .backend.log` = 0)
 *   ⇒ 「那条分支真被走到过」的凭据是**模型真的看见了它**
 *   (它出现在下一次请求的 messages 里)。
 *   假 LLM 把这个计数落盘 ⇒ 用例可以直接拿它当断言依据, 而不是靠猜。
 */
interface FakeLlmStats {
  requests: number
  tool_calls: Record<string, number>
  kb_unreliable_markers: number
}

/** 读假 LLM 的统计(读不到就当"没有" —— 由断言去红, 不静默放过)。 */
function readFakeLlmStats(): FakeLlmStats {
  const empty: FakeLlmStats = { requests: 0, tool_calls: {}, kb_unreliable_markers: 0 }
  if (!existsSync(FAKE_LLM_STATS_PATH)) return empty
  try {
    const raw = JSON.parse(readFileSync(FAKE_LLM_STATS_PATH, 'utf-8')) as Partial<FakeLlmStats>
    return {
      requests: Number(raw.requests ?? 0),
      tool_calls: raw.tool_calls ?? {},
      kb_unreliable_markers: Number(raw.kb_unreliable_markers ?? 0),
    }
  } catch {
    // ⚠️ 读失败(比如正好写到一半) ⇒ 当"没有"。断言会用 poll 重试,
    //   所以这里**不许**抛错 —— 抛了就成了"文件写得慢 = 用例失败"。
    return empty
  }
}

/**
 * ⭐⭐⭐ 夹具: 让隔离后端的**关键词路活起来** ⇒ 检索进入「半残」态。
 *
 * 背景 (为什么需要它):
 *   「半残」= 语义向量路故障(隔离后端**不挂**嵌入模型 —— 这是 E2E 环境的
 *   设计, 不是意外) + 关键词路活着(BM25 索引里有语料) ⇒ 只剩词面命中,
 *   命中**没被相关性校验过** ⇒ 后端判据判成「证据不可信」
 *   (`app/agents/retrieval_truth.py::classify_retrieval_evidence`)。
 *
 * ⚠️ 而「关键词路活着」**不是默认就有的**:
 *   隔离数据目录是空的 ⇒ BM25 索引文件不存在 ⇒ 关键词路整路故障
 *   ⇒ 检索是「**全空**」而不是「半残」⇒ 后端判据判成「没有证据」
 *   ⇒ 追问照样出现, 但**不会**带「语义检索不可用」那句说明。
 *   ⇒ 不铺这个夹具, 「弱证据必须说真话」这条契约在浏览器层**无法被验证**。
 *
 * 办法: 走产品**自己的**导入/删除流水线 ——
 *   删除文档会触发 `app/ingestion/ingest.py::_rebuild_bm25()`
 *   (从向量库读回语料重建索引) 并失效进程内缓存 ⇒ 关键词路复活。
 *
 * ⚠️ 探针文档必须**删掉**: 夹具不许给后面的用例留残留
 *   (挂起态会话会劫持后面用例的提问 —— 见本文件 afterEach 的注释)。
 */
async function ensureKeywordPathAlive(request: APIRequestContext): Promise<void> {
  const name = `e2e-hitl-weak-${Date.now()}.md`
  const doc = await uploadProbeDocument(
    request,
    name,
    ['# HITL 弱证据夹具', '', '唯一标识串: ZEBRAFISH-7391。'].join('\n'),
  )
  const del = await deleteProbeDocument(request, doc.id)
  expect(
    del.status,
    `删探针文档失败(${del.status}) ⇒ BM25 索引不会重建 ⇒ 关键词路不会复活`,
  ).toBe(200)
}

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
  await gotoModule(page, 'knowledge')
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
  await page.getByRole('button', { name: /新建会话/ }).click()
  await expect(page.locator('.ant-conversations-item').first()).toBeVisible({ timeout: 20_000 })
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
 * ⭐⭐⭐ 铺「半残」态的夹具 (见 `ensureKeywordPathAlive` 的完整说明)。
 *
 * ⚠️ 为什么要在钩子里自己放宽超时:
 *   导入/删除流水线要走一遍**真实导入**(本机没有嵌入模型 ⇒ 导入会失败到终态),
 *   可能超过配置文件里的默认 60s ⇒ 钩子超时会变成一条与断言无关的失败
 *   (症状: 看着像"用例挂了", 真因是钩子超时)。
 *   ⚠️ `test.beforeAll` 这个版本**不收** options 参数(只有 `(fn)` 与 `(title, fn)`),
 *   所以只能用 `test.setTimeout()` 在钩子内部设置。
 */
test.beforeAll(async ({ request }) => {
  test.setTimeout(300_000)
  await ensureKeywordPathAlive(request)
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

    // 提示条: 前端知道"有一个对话在等你补充信息"
    await expect(
      page.getByTestId('conversation-pending-banner'),
      '侧栏没有提示"有对话在等你补充信息" ⇒ 用户根本不知道有这么一条',
    ).toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 核心断言: 挂起的那条**没有被自动选中**
    //   ⇒ 它的追问不在屏幕上(选中才会显示)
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

  /**
   * ⭐⭐⭐ 弱证据态: 追问正文必须**说真话** —— 含「语义检索不可用」
   * ============================================================
   *
   * 契约 (2026-11-23 · 「检索半残」不许冒充命中):
   *   检索「半残」(语义向量路故障 + 只剩关键词路命中)时, 产品**不许**拿
   *   这份弱证据当答案直答 —— 它必须改走取证追问, **并且把"检索半残"这件事
   *   说给用户听**(后端 `app/agents/retrieval_truth.py`)。
   *
   * ⭐ 这条断言以前**只有后端守卫测试**覆盖 ⇒ 文案被改坏/被删, 浏览器级不会红。
   *   本用例把它钉到**浏览器层**: 界面上的追问正文 + 落库的 assistant 消息
   *   (两个独立来源交叉核对)。
   *
   * ⚠️ 断言为什么站得住(前提不是"环境恰好如此"):
   *   ① 夹具把检索推到「半残」态(关键词路复活 + 语义路故障);
   *   ② **先验证据**: 假 LLM 确实收到了 `[KB_UNRELIABLE]` 标记 ——
   *      它只可能由后端 `search_kb_tool` 在弱证据时产生
   *      ⇒ 证明"半残态真的被走到了", 后面那句文案才是**有前提**的断言;
   *   ③ 前提不成立时用例会**红**(不是跳过、不是放行) ⇒ 不许空过。
   */
  test('⭐⭐⭐ 弱证据态: 追问正文必须含「语义检索不可用」(说真话)', async ({
    page,
    request,
  }) => {
    await openChat(page)
    await newConversation(page)

    // ---------- 前提 0: 标记字面量没漂(否则下面那条计数永远为 0) ----------
    assertBackendMarkerUnchanged()

    const before = readFakeLlmStats()

    const question = `${DIAG_TRIGGER} 弱证据夹具: 服务启动报错 500，帮我排查`
    await send(page, question)

    await expect(
      page.getByText(RESUME_HINT).first(),
      '追问没出现 —— 造不出挂起态, 后面无从谈起',
    ).toBeVisible({ timeout: 180_000 })

    // ---------- 前提 1: 弱证据那条分支真的被走到了 ----------
    await expect
      .poll(
        async () => readFakeLlmStats().kb_unreliable_markers - before.kb_unreliable_markers,
        {
          timeout: 60_000,
          intervals: [1000],
          message:
            '本轮没有出现 [KB_UNRELIABLE] 标记 ⇒ 检索不是「半残」态 ' +
            '(要么语义路健康, 要么关键词路也没命中) ⇒ 无法验证「弱证据必须说真话」',
        },
      )
      .toBeGreaterThan(0)

    // ---------- 前提 2: kb_search 与 ask_user 都是**真调**的 ----------
    await expect
      .poll(
        async () =>
          (readFakeLlmStats().tool_calls['search_kb_tool'] ?? 0) -
          (before.tool_calls['search_kb_tool'] ?? 0),
        {
          timeout: 30_000,
          intervals: [1000],
          message: '假 LLM 没有真的调 search_kb_tool ⇒ 那条分支在浏览器层没被走到',
        },
      )
      .toBeGreaterThan(0)
    await expect
      .poll(
        async () =>
          (readFakeLlmStats().tool_calls['ask_user_tool'] ?? 0) -
          (before.tool_calls['ask_user_tool'] ?? 0),
        {
          timeout: 30_000,
          intervals: [1000],
          message:
            '假 LLM 没有真的调 ask_user_tool ⇒ 追问还是靠模型自由文本兜着, 不是剧本决定',
        },
      )
      .toBeGreaterThan(0)

    // ---------- 断言 1: 界面上的追问正文含「语义检索不可用」 ----------
    await expect
      .poll(
        async () => (await assistantBubbles(page)).some((t) => WEAK_EVIDENCE_NOTICE.test(t)),
        {
          timeout: 60_000,
          intervals: [1000],
          message:
            '追问正文里没有「语义检索不可用」 —— 后端在弱证据时必须把"检索半残"说给用户听 ' +
            '(app/agents/retrieval_truth.py::retrieval_unreliable_notice)',
        },
      )
      .toBe(true)

    // ---------- 断言 2: 落库的 assistant 消息也含它 (界面 ↔ 后端交叉核对) ----------
    const titlePrefix = question.slice(0, 16)
    let conv = await findConversation(request, titlePrefix)
    for (let i = 0; i < 20 && !conv; i++) {
      await new Promise((r) => setTimeout(r, 1000))
      conv = await findConversation(request, titlePrefix)
    }
    expect(conv, '后端没有这条会话 —— 追问没有落库').toBeTruthy()
    createdConversations.push(conv!.id)

    const detail = await apiGet<{ messages: MessageItem[] }>(
      request,
      `/api/conversations/${encodeURIComponent(conv!.id)}`,
    )
    const persisted = (detail.messages ?? [])
      .filter((m) => m.role === 'assistant')
      .map((m) => m.content)
      .join('\n')
    expect(
      persisted,
      '落库的 assistant 消息里没有「语义检索不可用」 ⇒ 刷新后这段说明就没了(界面飘过 ≠ 落库)',
    ).toMatch(WEAK_EVIDENCE_NOTICE)
  })

  /**
   * ⭐⭐ 反证: 健康态的回答里**不许**出现「语义检索不可用」
   * ============================================================
   *
   * 这条防的是「撒怀疑」: 后端在检索健康时也加这句, 用户就会觉得
   * "系统老是坏" —— 而真相是那次检索好得很。
   *
   * ⚠️ 为什么用 mock 而不是真跑一次"检索健康"的会话:
   *   隔离 E2E 后端**不挂嵌入模型**(这是 E2E 环境的设计, 不是意外)
   *   ⇒ 语义向量路恒故障 ⇒ 「检索健康」这个态在本机**根本造不出来**
   *   (真跑一次只会得到"半残"或"全空", 都不是健康态)。
   *   ⇒ 浏览器层能确定执行的反证是: **前端不许自己加这句话**
   *     (前端加 = 在所有答案上撒怀疑, 与后端无关)。
   *   ⇒ 后端那一半(检索健康 ⇒ 不加这句话)由后端守卫
   *     `backend/tests/agents/test_retrieval_truth_guard.py` 覆盖;
   *     要把它变成**浏览器级端到端**证据, 需要后端给检索层加一个
   *     "证据态注入点"(已作为提案交给技术总监 —— 本批未改后端)。
   *
   * ⚠️ 断言不许空过: 先钉住"mock 的答案**真的上屏了**", 再断言那句话不在。
   */
  test('⭐⭐ 反证: 健康态的回答里不许出现「语义检索不可用」(前端不许自己撒怀疑)', async ({
    page,
    request,
  }) => {
    // ⚠️ 标记放**开头**: 自动命名取首条消息前 20 字 ⇒ 标题里必含它
    //   ⇒ 能精确认出自己那条会话(不依赖"它是列表里的第几个")。
    const marker = `E2EMOCK${Date.now().toString(36)}`
    const mockAnswer = `${marker} 这是一段健康态的回答(检索正常, 不该带任何弱证据说明)。`
    // 收尾用: 这条用例新建了哪些会话(用 id 差集, 不依赖标题)
    const idsBefore = await conversationIds(request)

    // ⚠️ 只 mock 对话流这一个端点: 其余接口(会话列表/落库)仍走真实后端。
    await page.route('**/api/chat', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        headers: { 'Cache-Control': 'no-cache' },
        body:
          `data: ${JSON.stringify({ type: 'token', content: mockAnswer })}\n\n` +
          `data: ${JSON.stringify({
            type: 'done',
            conversation_id: 'mock-conv',
            interrupted: false,
          })}\n\n`,
      })
    })

    await openChat(page)
    await newConversation(page)
    await send(page, `${marker} 报销流程怎么走?`)

    // ⚠️ 先钉住"答案真的上屏" —— 否则"那句话不在"就是空过
    await expect(
      page.locator('.ant-bubble-content').filter({ hasText: marker }).first(),
      'mock 的答案没上屏 ⇒ 后面的"没有那句说明"就是空过',
    ).toBeVisible({ timeout: 60_000 })

    await expect(
      page.getByText(WEAK_EVIDENCE_NOTICE),
      '前端自己给健康态的回答加了「语义检索不可用」 ⇒ 在所有答案上撒怀疑',
    ).toHaveCount(0)

    // 收尾: "新建会话"会真的 POST /api/conversations ⇒ 这条用例建了一条会话,
    //   必须删掉(不给后面的用例留残留 —— 见本文件 afterEach 的注释)。
    // ⚠️ 用**id 差集**而不是按标题找: 标题依赖"自动命名 + flushPendingTitle"
    //   都跑过, 万一其中一个没成, 按标题就找不回来 ⇒ 残留一条空会话。
    const created = [...(await conversationIds(request))].filter((id) => !idsBefore.has(id))
    createdConversations.push(...created)
  })
})
