/**
 * ============================================================
 * chat.spec.ts — 对话链路（浏览器级 · S5 单模块 IA）
 * ============================================================
 *
 * 守两件事（只有真浏览器 + 真 SSE 才看得见）：
 *   1. 用户提问 → 流式回答上屏（气泡有正文，不是空气泡）→ 会话落库（后端真值）。
 *   2. ⭐ 多智能体委派轨迹：主管调 `dispatch_to_agent` 分派诊断专家 ⇒
 *      SSE `agent` 事件（start/result）⇒ 对话流里长出 `agent-trail-row`
 *      （`AgentActivityBar` 把同一次委派合成一行）。这是 S4 中心型编排的
 *      前端可见面 —— 假 LLM 剧本只在用户话里出现 `E2E_DISPATCH_TRIGGER`
 *      时才调 `dispatch_to_agent`（口令由 globalSetup 从假 LLM 侧转交，
 *      用例不手抄）。
 *
 * ⚠️ 本环境没挂嵌入模型（内存不足）⇒ 检索路降级；但不影响 SSE 链路与
 *    `agent` 事件。若检索相关用例需要真模型，按 `E2E_RETRIEVAL_AVAILABLE` skip。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { apiGet } from './api'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 180_000 })

const DISPATCH_TRIGGER = process.env.E2E_DISPATCH_TRIGGER ?? ''

/** 等对话画布就绪（登录后默认画布就是 chat）。 */
async function openChat(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'chat')
  await expect(page.getByPlaceholder('输入您的问题...').first()).toBeVisible({ timeout: 20_000 })
}

/** 等最末一条助手气泡有正文（降级档也能过的最小判据）。 */
async function waitForAnswer(page: Page, timeoutMs = 150_000): Promise<void> {
  await expect
    .poll(
      async () => {
        const bubbles = await page
          .locator('.ant-bubble-content')
          .evaluateAll((els) => els.map((e) => ((e as HTMLElement).innerText || '').trim()))
          .catch(() => [] as string[])
        return (bubbles[bubbles.length - 1] ?? '').length
      },
      { timeout: timeoutMs, intervals: [1500], message: `${timeoutMs}ms 内没有拿到任何回答` },
    )
    .toBeGreaterThan(0)
}

/** 当前会话落库（后端真值：按最近更新的会话找）。 */
async function latestConversation(
  request: APIRequestContext,
): Promise<{ id: string; title: string } | undefined> {
  const data = await apiGet<{ conversations: { id: string; title: string }[] }>(
    request,
    '/api/conversations?limit=20&offset=0',
  )
  return (data.conversations ?? [])[0]
}

test.describe('对话 · 流式与落库', () => {
  test('提问 → 回答上屏 → 会话落库', async ({ page, request }) => {
    await openChat(page)
    const question = `S5 e2e 普通问答 ${Date.now()}`
    const input = page.getByPlaceholder('输入您的问题...').first()
    await input.fill(question)
    await input.press('Enter')

    // 用户气泡里是自己的原话
    await expect(page.getByText(question).first()).toBeVisible({ timeout: 15_000 })
    // 助手气泡有正文（不是空气泡）
    await waitForAnswer(page)
    // 正常路径不该出现错误横幅
    await expect(page.getByTestId('chat-status-banner')).toHaveCount(0)
    // 会话落库：后端的最近会话标题来自首条消息
    const conv = await latestConversation(request)
    expect(conv?.title ?? '').toContain('S5 e2e 普通问答')
  })
})

test.describe('对话 · 多智能体委派轨迹', () => {
  test('主管分派诊断专家 ⇒ 专家轨迹行 + 完成标记', async ({ page }) => {
    test.skip(!DISPATCH_TRIGGER, 'globalSetup 没有交出 E2E_DISPATCH_TRIGGER（假 LLM 侧口令）')
    await openChat(page)
    const input = page.getByPlaceholder('输入您的问题...').first()
    await input.fill(`请诊断 EQ-0001 当前报警原因并给出证据（离线档口令 ${DISPATCH_TRIGGER}）`)
    await input.press('Enter')

    // 轨迹行：诊断专家被委派（由 ops_lead 委派）
    const trail = page.getByTestId('agent-trail-row').filter({ hasText: 'diagnostician' }).first()
    await expect(trail).toBeVisible({ timeout: 120_000 })
    await expect(trail).toContainText('diagnostician')
    await expect(trail).toContainText('ops_lead')

    // 最终回答上屏（主管汇总后收尾）
    await waitForAnswer(page)
    // 轨迹行最终带完成/失败状态（不是一直"执行中"）
    await expect(
      page.getByTestId('agent-trail-row').filter({ hasText: 'diagnostician' }).first(),
    ).toContainText(/完成|失败/, { timeout: 120_000 })
  })
})
