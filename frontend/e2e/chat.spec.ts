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
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'

test.use({ storageState: AUTH_STATE_PATH })

/**
 * ⭐ 为什么是 serial 而不是并行/独立:
 *   隔离后端关掉了模型预热(VRSTAFF_DISABLE_MODEL_WARMUP=1), 于是**第一次**检索
 *   要在请求路径上同步冷加载 bge-m3。本机 CPU 实测这一步以**分钟**计
 *   (backend/tests_e2e/conftest.py:276-290 已把这个事实写在案: "首次 embed
 *   落在请求路径上, 本机 CPU 实测 >4 分钟 —— 慢, 但能跑完")。
 *   模型一旦加载就常驻, 后续用例都是热路径。
 *
 *   所以第一条用例单独背这笔冷启动预算(10 分钟), 后面的用普通预算。
 *   用 `describe.serial`: 冷启动那条红了, 后面三条**跳过**并说明原因,
 *   而不是变成四条各自"超时"的红 —— 后者会把一个环境事实报成四个产品缺陷,
 *   排障方向直接被带偏。
 */
test.describe.configure({ timeout: 180_000 })

/** 首轮问答要背冷加载预算。 */
const COLD_START_TIMEOUT = 600_000

/**
 * ⭐ 检索类用例的开关。
 * globalSetup 会**先探一次**"模型权重能不能读" (见 globalSetup.probeRetrievalCapability),
 * 结果写进 E2E_RETRIEVAL_AVAILABLE。读不动时这里整组 skip 并说明原因 ——
 * 显式 skip 好过硬挂到超时: 后者会被读成"对话功能坏了"。
 */
const RETRIEVAL_OK = process.env.E2E_RETRIEVAL_AVAILABLE === '1'
const SKIP_REASON =
  '检索链路在本环境不可用 —— 要么读不出 bge-m3 权重文件(pytorch_model.bin), ' +
  '要么隔离环境没有挂模型目录(内存不足以常驻 bge-m3 + reranker 两个 ~2GB 模型)。' +
  '这是环境事实(安全软件/磁盘 I/O/内存), 不是产品缺陷; 环境满足后本组会自动恢复运行。'

/** 打开对话视图并等输入框就绪。 */
async function openChat(page: Page): Promise<void> {
  await page.goto('/')
  await page.getByTestId('nav-chat').click()
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
}

/** 发一条消息并等 AI 气泡出现(假 LLM 会回声这句话)。 */
async function ask(page: Page, question: string, timeoutMs = 60_000): Promise<void> {
  const input = page.getByPlaceholder('输入您的问题...')
  await input.fill(question)
  await input.press('Enter')
  // 回声前缀是假 LLM 的固定契约(_derive_reply), 出现即代表整条链路跑通
  // ⚠️ timeout 由调用方给: 第一条用例要背**冷加载 bge-m3 + reranker** 的
  //   预算(本机 CPU 实测 >4 分钟, 见 COLD_START_TIMEOUT), 后面三条是热路径。
  //   之前这里写死 150s, 而用例超时是 600s —— 于是**冷启动那条永远卡在
  //   150s 的 expect 上**, 报"回声没出现", 实际是模型还在加载。
  await expect(page.getByText(/（假 LLM）已收到/).first()).toBeVisible({ timeout: timeoutMs })
}

test.describe.serial('对话（浏览器级）', () => {
  test.skip(!RETRIEVAL_OK, SKIP_REASON)

  test('首轮问答能跑通（冷启动预算）', async ({ page }) => {
    // 这条用例的作用不只是"问一句": 它同时是**其余用例的预热条件**。
    // 它红了, serial 会把后面三条跳过并指向这里。
    test.setTimeout(COLD_START_TIMEOUT)
    await openChat(page)
    await ask(page, '报销流程是怎样的?', COLD_START_TIMEOUT)

    // 用户原话仍在气泡里 —— 证明输入确实发出去了
    await expect(page.getByText('报销流程是怎样的?').first()).toBeVisible()
    // ⚠️ 失败/终止横幅是 chat-status-banner; 正常路径下它不该存在
    await expect(page.getByTestId('chat-status-banner')).toHaveCount(0)
  })

  test('处理链路可展开, 且真的渲染出了环节', async ({ page }) => {
    await openChat(page)
    await ask(page, '报销流程是怎样的?')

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
    await expect(rail).toBeVisible({ timeout: 30_000 })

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

    // 环节节点确实渲染出了几步(而不是空轨道)
    const nodes = page.getByTestId('rail-node')
    expect(await nodes.count(), '处理链路一个环节都没渲染, 用户看不到"它做了什么"').toBeGreaterThan(0)
  })

  test('回答真的落库: 刷新后能从历史里重新打开', async ({ page }) => {
    await openChat(page)
    await ask(page, '报销流程是怎样的?')

    await page.reload()
    await page.getByTestId('nav-chat').click()

    // ⚠️ 刷新后**不会**自动选中上一次会话 —— 侧栏把会话列出来, 要点进去才加载消息。
    //   (实测: 消息确实已落库, 但直接断言正文会得到 "element(s) not found"。
    //   这不是持久化缺陷, 是"刷新后自动恢复当前会话"这个假设不成立。)
    //   这里顺带把路径走完整: 落库 → 列在历史里 → 能重新打开 → 正文还在。
    const entry = page.getByText('新对话', { exact: false }).first()
    await expect(entry, '刷新后侧栏没有列出这条会话 —— 落库或列表接口有问题').toBeVisible({
      timeout: 30_000,
    })
    await entry.click()
    await expect(page.getByText('报销流程是怎样的?').first()).toBeVisible({ timeout: 30_000 })
  })

  test('切到别的视图再回来, 对话内容不丢', async ({ page }) => {
    await openChat(page)
    await ask(page, '报销流程是怎样的?')

    await page.getByTestId('nav-employees').click()
    await expect(page.getByTestId('employee-card-finance')).toBeVisible({ timeout: 20_000 })

    await page.getByTestId('nav-chat').click()
    await expect(page.getByText('报销流程是怎样的?').first()).toBeVisible({ timeout: 60_000 })
  })
})
