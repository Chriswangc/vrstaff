/**
 * ============================================================
 * chat.spec.ts — 对话流式与溯源（浏览器级）
 * ============================================================
 *
 * 守住的是**只有真浏览器 + 真 SSE 才看得见**那一层:
 *   SSE 逐 token 到达 → streamBuffer 的 rAF 合并 → Bubble.List 里长出 AI 气泡
 *   → 会话落库 → 侧栏历史多出一条 → 处理链路可展开 → 引用来源可点。
 *
 * ⚠️ 为什么这里的超时给到 180s 而不是默认 60s:
 *   隔离后端关掉了模型预热(VRSTAFF_DISABLE_MODEL_WARMUP=1), 于是**首次**检索
 *   要在请求路径上冷加载 bge-m3 + reranker(本机实测冷加载 ~20s、首查 ~10s)。
 *   这不是"慢", 是环境事实。把超时写死 60s 只会得到一条"偶发超时"的红,
 *   而它与被测行为无关 —— 超时应当覆盖真实成本, 而不是掩盖它。
 *
 * ⚠️ 为什么断言"回声"而不是固定文案:
 *   假 LLM 会把**最后一条 user 消息**回显出来(见 fake_llm_server._derive_reply)。
 *   于是"模型确实看见了这句提问"这件事变成了可断言的 —— 如果哪次改坏到
 *   提问根本没送到模型, 这条用例会立刻红, 而不是安静地通过一个固定串。
 *
 * ⭐⭐⭐ 2026-10-29(批次 8-E)把 skip 门**收窄**了 —— 原来整组 4 条按
 *   `E2E_RETRIEVAL_AVAILABLE` 一起 skip, 于是:
 *   · 本机(读不出 bge-m3 权重)一条都跑不到 —— 对话主链路在本机**零覆盖**;
 *   · 更糟的是**门把腐烂也一起藏住了**: 第 3 条断言侧栏出现 '新对话',
 *     而自动命名早已把标题换成"首条消息前 20 字" ⇒ 这条断言**早就过期了**,
 *     只是被门挡着, 从来没人看见它红。
 *   ⇒ 现在把**两类断言**分开:
 *     · 「需要检索」: 证明"模型真的看见了这句话"(靠假 LLM 回声) ⇒ 仍受检索门管;
 *     · 「只测链路」: 落库 / 处理链路 / 切视图不丢 ⇒ **降级档也能跑**。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })

/**
 * ⭐ 为什么是 serial 而不是并行/独立:
 *   隔离后端关掉了模型预热(VRSTAFF_DISABLE_MODEL_WARMUP=1), 于是**第一次**检索
 *   要在请求路径上同步冷加载 bge-m3。本机 CPU 实测这一步以**分钟**计
 *   (backend/tests_e2e/conftest.py:276-290 已把这个事实写在案)。
 *   模型一旦加载就常驻, 后续用例都是热路径。
 *
 *   所以第一条用例单独背这笔冷启动预算, 后面的用普通预算。
 *   用 `describe.serial`: 冷启动那条红了, 后面几条**跳过**并说明原因,
 *   而不是变成四条各自"超时"的红 —— 后者会把一个环境事实报成四个产品缺陷,
 *   排障方向直接被带偏。
 */
test.describe.configure({ timeout: 300_000 })

/** 首轮问答要背冷加载预算。 */
const COLD_START_TIMEOUT = 600_000

/**
 * ⭐ 检索类用例的开关。
 * globalSetup 会**先探一次**"模型权重能不能读" (见 globalSetup.probeRetrievalCapability),
 * 结果写进 E2E_RETRIEVAL_AVAILABLE。读不动时这里显式 skip 并说明原因 ——
 * 显式 skip 好过硬挂到超时: 后者会被读成"对话功能坏了"。
 */
const RETRIEVAL_OK = process.env.E2E_RETRIEVAL_AVAILABLE === '1'
const SKIP_REASON =
  '检索链路在本环境不可用 —— 要么读不出 bge-m3 权重文件(pytorch_model.bin), ' +
  '要么隔离环境没有挂模型目录(内存不足以常驻 bge-m3 + reranker 两个 ~2GB 模型)。' +
  '这是环境事实(安全软件/磁盘 I/O/内存), 不是产品缺陷; 环境满足后本组会自动恢复运行。'

interface ConversationItem {
  id: string
  title: string
  message_count?: number
}

/** 打开对话视图并等输入框就绪。 */
async function openChat(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'chat')
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
}

/**
 * ⭐⭐ 等"助手气泡有内容" —— **不依赖检索**的判据。
 *
 *   降级档下检索全断, 产品**正确地**答"我答不了, 建议转人工"(safety 层改写),
 *   假 LLM 的回声**不会**出现在界面上 ⇒ 用回声当判据必然超时。
 *   而"气泡有内容"在两种环境下都成立 ⇒ 链路级断言不必再受检索门管。
 *
 *   ⚠️ 判据是"有内容"而不是"气泡出现了" —— 降级档最典型的坏形态就是**空气泡**
 *   (占位在, 内容空), 那样用户看到的是"我问了一句, 它啥也没说"。
 */
async function askAndWaitForAnswer(page: Page, question: string, timeoutMs = 180_000): Promise<void> {
  const input = page.getByPlaceholder('输入您的问题...')
  await input.fill(question)
  await input.press('Enter')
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
      { timeout: timeoutMs, intervals: [2000], message: `${timeoutMs}ms 内没有拿到任何回答` },
    )
    .toBeGreaterThan(0)
}

/**
 * ⭐ 等假 LLM 的**回声** —— **依赖检索**的判据。
 *
 *   回声证明"模型确实看见了这句提问"(假 LLM 把最后一条 user 消息回显出来)。
 *   这条判据只在检索可用时成立 ⇒ 只用于"需要检索"的那一档。
 */
async function askAndWaitForEcho(page: Page, question: string, timeoutMs = 180_000): Promise<void> {
  const input = page.getByPlaceholder('输入您的问题...')
  await input.fill(question)
  await input.press('Enter')
  await expect(page.getByText(/（假 LLM）已收到/).first()).toBeVisible({ timeout: timeoutMs })
}

/** 侧栏里那条会话(按标题前缀找)。 */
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

// ============================================================
// 一、需要检索的档：证明"模型真的看见了这句话"
// ============================================================

test.describe.serial('对话 · 需要检索的档（浏览器级）', () => {
  test('⭐ 首轮问答能跑通（模型真的看见了这句话）', async ({ page }) => {
    // ⚠️ skip 放在**用例体内**而不是 describe 层 ——
    //   放 describe 层会把这**整组**都跳掉(原来 4 条一起跳, 于是全组零覆盖)。
    test.skip(!RETRIEVAL_OK, SKIP_REASON)
    // 这条用例的作用不只是"问一句": 它同时是**其余用例的预热条件**。
    test.setTimeout(COLD_START_TIMEOUT)

    await openChat(page)
    await askAndWaitForEcho(page, '报销流程是怎样的?', COLD_START_TIMEOUT)

    // 用户原话仍在气泡里 —— 证明输入确实发出去了
    await expect(page.getByText('报销流程是怎样的?').first()).toBeVisible()
    // ⚠️ 失败/终止横幅是 chat-status-banner; 正常路径下它不该存在
    await expect(page.getByTestId('chat-status-banner')).toHaveCount(0)
  })

  /**
   * ⭐⭐ 「处理链路可展开」**也属于这一档** —— 而且理由不是"它要检索",
   * 是**更硬**的一条: 转人工时界面**按设计**不渲染 TraceRail。
   *
   *   ChatWindow.tsx:
   *     {transfer ? <TransferHandoff/> : (showTraceRail && <TraceRail/>)}
   *   —— 两者**互斥**。
   *
   *   而降级档下检索全断 ⇒ 知识管家答"没找到相关文档" ⇒ safety 层判为
   *   「本轮未解决」⇒ 追加转人工提示并置 should_transfer ⇒ 界面显示的是
   *   **转交卡片**(已转接至人工坐席 / 拨打 6000 / 新建工单), **没有**处理链路。
   *
   *   ⇒ 这不是缺陷, 是设计: 转人工时给用户看的是"下一步怎么做",
   *     而不是内部链路。⇒ 断言"处理链路存在"必须落在**不转人工**的那条路径上。
   */
  test('⭐ 处理链路可展开, 且真的渲染出了环节', async ({ page }) => {
    test.skip(!RETRIEVAL_OK, SKIP_REASON)
    test.setTimeout(COLD_START_TIMEOUT)

    await openChat(page)
    await askAndWaitForEcho(page, '报销流程是怎样的?')

    // ⭐⭐ 这个用例踩过三次竞态, 根因是 **D6 的状态机**:
    //   "流式中自动展开、**完成后自动收起**、用户手动切换优先"。
    //   旧写法是"读到 aria-expanded=true 就不点" —— 可那一刻**还在流**,
    //   下一瞬间流完就自动收起, 于是 `.rail-expanded` 永远等不到,
    //   报出来的是"element(s) not found", 看起来像"处理链路没渲染"。
    //   (实测: 40 条那轮绿、这轮红, 纯时序问题。)
    //
    // 现在按**状态机的真实顺序**来, 每一步都可判定:
    //   1) 流结束 —— 最后一条消息上的「重新生成」按钮只在 !isStreaming 时渲染;
    //   2) D6 的自动收起落地 —— aria-expanded 变成 false;
    //   3) 手动展开 —— 此刻已经没有 phase 跃迁, 状态稳定, 不会被再收起。
    const rail = page.getByRole('button', { name: /的处理链路/ }).last()
    // ⚠️ 先在**流式中**确认轨道存在: 流结束时若一个环节都没留下,
    //   TraceRail 会 return null(不留空壳), 那时再找它就晚了。
    await expect(rail).toBeVisible({ timeout: 60_000 })

    // 1) 流结束 —— 最后一条消息上的「重新生成」按钮只在 !isStreaming 时渲染
    await expect(
      page.getByRole('button', { name: /重新生成/ }).last(),
      '回答流没有结束 —— 最后一条消息上还没有「重新生成」按钮',
    ).toBeVisible({ timeout: 60_000 })

    // 2) D6 的自动收起落地
    await expect(rail, '流结束后处理链路没有自动收起').toHaveAttribute('aria-expanded', 'false', {
      timeout: 10_000,
    })

    // 3) 手动展开 —— 此刻已无 phase 跃迁, 状态稳定, 不会被再收起
    await rail.click()
    await expect(page.locator('.rail-expanded').last()).toBeVisible({ timeout: 20_000 })

    // 工具活动行确实渲染出了几行(而不是空壳)
    // ⭐ 2026-12-09 视觉重构: 圆点轨道已删 (它按 step 事件条数画, 而一次工具调用
    //   推两条事件 ⇒ 轨道表达的是"事件条数"不是"做了几件事"); 现在展开态里是
    //   **一次调用一行**的工具活动行。
    const rows = page.getByTestId('tool-row')
    expect(await rows.count(), '处理链路一个工具都没渲染, 用户看不到"它做了什么"').toBeGreaterThan(0)
  })
})

// ============================================================
// 二、只测链路的档：降级档也能跑
// ============================================================

test.describe.serial('对话 · 链路档（浏览器级 · 降级也能跑）', () => {
  test('⭐ 回答真的落库: 刷新后能从历史里重新打开', async ({ page, request }) => {
    await openChat(page)

    // ⭐⭐ 提问里带**唯一标记** —— 侧栏标题是"首条消息前 20 字",
    //   拿它当锚点就得能**唯一**认出自己那条会话。
    //   ⚠️ 旧写法找的是 '新对话' —— 那是**自动命名之前**的占位标题,
    //     早就过期了(被 skip 门藏着, 从来没人看见它红)。
    //
    // ⚠️⚠️ 标记里**不能用长数字串**: 界面上正文会被**脱敏**
    //   (长数字串打成 `E2E179****380258`) ⇒ 用原文做界面断言必然找不到。
    //   而**侧栏标题不脱敏** ⇒ 侧栏锚点用原文没问题。
    //   ⇒ base36 时间戳: 8 位、无长数字串、唯一性够用。
    const marker = `E2E-${Date.now().toString(36)}`
    const question = `${marker} 报销流程是怎样的?`
    await askAndWaitForAnswer(page, question)

    await page.reload()
    await gotoView(page, 'chat')

    // ⚠️ 刷新后**不会**自动选中上一次会话 —— 侧栏把会话列出来, 要点进去才加载消息。
    //   (实测: 消息确实已落库, 但直接断言正文会得到 "element(s) not found"。
    //   这不是持久化缺陷, 是"刷新后自动恢复当前会话"这个假设不成立。)
    //   这里顺带把路径走完整: 落库 → 列在历史里 → 能重新打开 → 正文还在。

    // ⭐ 标题取**后端**的真值(自动命名规则只在前端有一份,
    //   用例里不该再抄一份截断规则 —— 抄了就会漂)。
    let conv = await findConversation(request, marker)
    for (let i = 0; i < 20 && !conv; i++) {
      await new Promise((r) => setTimeout(r, 1000))
      conv = await findConversation(request, marker)
    }
    expect(conv, '后端没有这条会话 —— 回答没落库').toBeTruthy()

    // ---------- 交叉核对 1/2: 后端里消息真的在(原文, 未脱敏) ----------
    const detail = await apiGet<{ messages: { role: string; content: string }[] }>(
      request,
      `/api/conversations/${encodeURIComponent(conv!.id)}`,
    )
    const messages = detail.messages ?? []
    const userMsg = messages.find((m) => m.role === 'user')
    expect(userMsg, '后端没有 user 消息 —— 用户提问没落库').toBeTruthy()
    expect(
      userMsg!.content.startsWith(marker),
      `落库的用户消息不是我们那条: ${userMsg!.content.slice(0, 40)}`,
    ).toBe(true)
    expect(
      messages.some((m) => m.role === 'assistant'),
      '后端没有 assistant 消息 —— 回答没落库',
    ).toBe(true)

    // ---------- 交叉核对 2/2: 界面上点开这条会话, 消息真的渲染出来了 ----------
    const entry = page.locator('.ant-conversations-item').filter({ hasText: conv!.title }).first()
    await expect(entry, '刷新后侧栏没有列出这条会话 —— 落库或列表接口有问题').toBeVisible({
      timeout: 30_000,
    })
    await entry.click()

    // ⚠️ 判据是"**有两条气泡**"(用户 + 助手), 不是"某句原文出现在页面上" ——
    //   页面上的正文会**脱敏**(长数字串被打码), 拿原文断言必然找不到。
    //   精确文本的断言放在上面**后端**那一侧(它返回原文)。
    await expect
      .poll(
        async () => await page.locator('.ant-bubble-content').count(),
        {
          timeout: 30_000,
          intervals: [1000],
          message: '点开会话后没有渲染出消息 —— 会话详情没加载出来',
        },
      )
      .toBeGreaterThanOrEqual(2)
  })

  test('⭐ 切到别的视图再回来, 对话内容不丢', async ({ page }) => {
    await openChat(page)
    // ⚠️ 标记里不能用长数字串(界面正文会脱敏) ⇒ base36, 见上面那条的注释
    const question = `E2E-${Date.now().toString(36)} 切视图不丢`
    await askAndWaitForAnswer(page, question)

    await gotoView(page, 'employees')
    await expect(page.getByTestId('employee-card-hr_assistant')).toBeVisible({ timeout: 20_000 })

    await gotoView(page, 'chat')
    // ⚠️ 判据是"气泡还在"(至少两条), 不是"原文还在" —— 正文会被脱敏
    await expect
      .poll(
        async () => await page.locator('.ant-bubble-content').count(),
        {
          timeout: 60_000,
          intervals: [1000],
          message: '切走再切回来, 对话内容不见了',
        },
      )
      .toBeGreaterThanOrEqual(2)
  })
})
