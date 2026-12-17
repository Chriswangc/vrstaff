/**
 * ============================================================
 * hitl.spec.ts — HITL 追问：挂起 → 追问上屏 → 用户回复 → 图恢复（浏览器级 · S5）
 * ============================================================
 *
 * 真 human-in-the-loop：`ask_user` 工具触发 `interrupt()` 挂图（状态持久化
 * 在 checkpointer）→ SSE `interrupt` 事件下发追问 → 用户回复后走
 * `Command(resume)` 恢复 → 拿到第二轮回答。
 *
 * 触发口令来自假 LLM 侧（`globalSetup → E2E_DIAG_TRIGGER`），用例不手抄。
 * 桥接里的诊断剧本（`knowledge_search` → `ask_user`）只在用户话里带这个
 * 口令时命中。
 *
 * ⚠️ 每条用例用完**必须删掉自己建的会话**：挂起态的会话会被自动选中，
 * 下一条用例的提问会被当成对旧追问的回复（`Command(resume)`）—— 极像
 * "新问题被吞了"的产品缺陷，实为残留污染。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiDelete, apiGet } from './api'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 180_000 })

const DIAG_TRIGGER = process.env.E2E_DIAG_TRIGGER ?? ''

/** 前端收到 `interrupt` 事件时追加到助手气泡的那句提示（产品自己的锚点）。 */
const RESUME_HINT = /请直接回复上述信息/

interface ConversationItem {
  id: string
  title: string
  pending_interrupt?: boolean
}

const createdConversations: string[] = []

async function openChat(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'chat')
  await expect(page.getByPlaceholder('输入您的问题...').first()).toBeVisible({ timeout: 20_000 })
}

async function newConversation(page: Page): Promise<void> {
  await page.getByRole('button', { name: /新建会话/ }).first().click()
  await expect(page.getByPlaceholder('输入您的问题...').first()).toBeVisible({ timeout: 20_000 })
}

async function send(page: Page, text: string): Promise<void> {
  const input = page.getByPlaceholder('输入您的问题...').first()
  await input.fill(text)
  await input.press('Enter')
}

async function assistantBubbles(page: Page): Promise<string[]> {
  return page
    .locator('.ant-bubble-content')
    .evaluateAll((els) => els.map((e) => ((e as HTMLElement).innerText || '').trim()))
    .catch(() => [] as string[])
}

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

test.afterEach(async ({ request }) => {
  for (const id of createdConversations.splice(0)) {
    const ok = await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
    if (!ok) console.warn(`[hitl] 删会话 ${id} 失败 —— 它可能还会劫持后面的用例`)
  }
})

test.describe('HITL · 追问与恢复', () => {
  test('排障提问 → 图真的挂起，追问上屏且落库', async ({ page, request }) => {
    await openChat(page)
    const before = await conversationIds(request)
    await newConversation(page)

    const question = `${DIAG_TRIGGER} 服务启动报错 500，帮我排查`
    await send(page, question)

    await expect(
      page.getByText(RESUME_HINT).first(),
      '排障提问后没有出现"请直接回复上述信息" —— 图没有挂起, 或 interrupt 事件没下发',
    ).toBeVisible({ timeout: 150_000 })

    // 交叉核对：后端真的多了一条**挂起**会话（pending_interrupt=true），assistant 消息非空
    let created: string[] = []
    let detail: { messages: { role: string; content: string }[] } | null = null
    for (let i = 0; i < 20; i++) {
      const list = await apiGet<{ conversations: ConversationItem[] }>(
        request,
        '/api/conversations?limit=200&offset=0',
      )
      const fresh = (list.conversations ?? []).filter((c) => !before.has(c.id))
      const pending = fresh.find((c) => c.pending_interrupt)
      if (pending) {
        created = [pending.id]
        detail = await apiGet<{ messages: { role: string; content: string }[] }>(
          request,
          `/api/conversations/${encodeURIComponent(pending.id)}`,
        )
        break
      }
      await new Promise((r) => setTimeout(r, 500))
    }
    for (const id of created) createdConversations.push(id)
    expect(created.length, '后端没有 pending_interrupt 的新会话 —— 追问没有落库').toBe(1)

    // 刷新后挂起横幅可见（服务端口径的 pending_count）— 横幅点一下跳到那条会话
    await page.reload()
    await expect(page.getByTestId('conversation-pending-banner')).toBeVisible({ timeout: 20_000 })

    const persisted = (detail!.messages ?? [])
      .filter((m) => m.role === 'assistant')
      .map((m) => m.content)
      .join('\n')
    expect(persisted.length, '落库的 assistant 消息是空的 (追问没被持久化)').toBeGreaterThan(0)
  })

  test('用户回复补充信息 → 图真的恢复（多了一个助手气泡）', async ({ page, request }) => {
    await openChat(page)
    const before = await conversationIds(request)
    await newConversation(page)

    const question = `${DIAG_TRIGGER} 另一个报错 502，帮我排查`
    await send(page, question)
    await expect(page.getByText(RESUME_HINT).first(), '追问没出现, 后续无从谈起').toBeVisible({
      timeout: 150_000,
    })

    const after = await conversationIds(request)
    for (const id of [...after].filter((x) => !before.has(x))) createdConversations.push(id)

    const bubblesBefore = (await assistantBubbles(page)).length
    await send(page, '补充: 日志里是 NullPointerException, 发生在 ApiDt.java:390')

    await expect
      .poll(async () => (await assistantBubbles(page)).length, {
        timeout: 150_000,
        intervals: [2000],
        message: '用户回复后没有新的回答 —— 图没有恢复(卡在挂起态)',
      })
      .toBeGreaterThan(bubblesBefore)
  })
})
