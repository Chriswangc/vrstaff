/**
 * ============================================================
 * conversationLifecycle.spec.ts — 会话生命周期 · 切走即中止（浏览器级 · 8-V）
 * ============================================================
 *
 * 为什么要有这一份:
 *   8-V 探针在**会话生命周期**这一族里坐实了 8 条缺陷, 其中 D1 是最高危的一条:
 *
 *     「用户在 A 的回答还在生成时切到 B ⇒ A 的回答被写进 B」
 *
 *   ⇒ A 的答案没了, B 的正文里混进了别人那一轮的话。
 *
 * ⭐ 为什么 vitest 那层不够（browser 层到底补的是什么）:
 *   frontend/tests/conversationLifecycle.test.ts 守的是**store 动作**:
 *   落点按会话 id 归属、切走即中止、删挂起会话横幅同步……
 *   ⇒ 它**不覆盖真实点击**——"左栏点一下会不会真的中止"这件事,
 *     在 vitest 里只能写成**源码锚点**（那是在验写法, 不是验效果）。
 *   ⇒ 本文件用**真实点击** + **手写 SSE 帧**把那条链路的**效果**钉住。
 *
 * ⭐⭐⭐ 为什么不用真后端 + 假 LLM, 而是拦 /api/chat 自己发帧:
 *   · 真链路下"生成途中"这个窗口**不可控**（假 LLM 多快、多慢都不确定）;
 *   · 而本条断言要的恰恰是**那个窗口**: 答案还在往上传的时候,
 *     用户点了另一条会话。
 *   ⇒ 自己发帧 ⇒ 帧的**内容**与**长度**都可控 ⇒ 窗口可造 ⇒ 断言可写。
 *   ⇒ 代价: 这条用例**不覆盖后端**（后端那条由 backend/tests 覆盖）。
 *
 * ⭐⭐⭐ 拦截路由**必须用 URL 判定函数, 绝不能用 glob**:
 *   glob 会把 vite 的源码模块（/src/api/chat.ts）一起拦掉 ⇒ 模块图断掉
 *   ⇒ 外壳永远不挂 ⇒ 所有用例在第一步就红（症状像"登录态坏了"）。
 *   ⇒ 只按 pathname 判。
 *
 * ⭐ 断言纪律:
 *   · 全部断**效果**: 界面上的字落在哪条会话、界面上有没有说谎；
 *   · 每条否定断言都配一条**肯定断言**（正对照），否则"永远空"也能绿；
 *   · 否定断言**带超时**（不是立刻判）——「切走后 B 里不该出现那半段字」
 *     必须**等一段时间**才成立 ⇒ 立刻判等于没判。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { openSettings } from './nav'
import { apiDelete, apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 180_000 })

/** 第一段的标记 —— 用来确认"这一轮真的开始了"。 */
const MARKER_HEAD = 'ZZ8V头段'
/** 第二段的标记 —— 放在**长文本的末尾**（见下）。 */
const MARKER_TAIL = 'ZZ8V尾段'

/**
 * ⭐⭐⭐ 第二段必须是**长文本**, 而且标记放在**末尾**。
 *
 * 为什么:
 *   前端有一个**打字机缓冲**（stores/streamBuffer.ts）: token 进队列,
 *   由 rAF 匀速放出 ⇒ 一段长回答要放十几秒。
 *   ⇒ 这十几秒就是本条用例要的「生成途中」窗口。
 *
 *   而标记必须在**末尾**: 缓冲是**按顺序**放的 ⇒ 末尾的字**最后**才出现。
 *   ⇒ 切走之后它才到达 ⇒ 才谈得上"它落到哪条会话"。
 *   (若标记在开头, 它会在切走**之前**就显示出来 ⇒ 那条断言恒绿 = 空跑。)
 *
 * ⭐⭐⭐ 长度为什么是 12000:
 *   打字机约 700 字/秒 ⇒ 12000 字要放 **~17 秒**。
 *   ⇒ 断言里"切走后这一轮必须**立刻**结束"的超时取 3 秒:
 *     修好后(切走即中止)它会在**几十毫秒**内消失 ⇒ 3 秒足够宽松;
 *     没修的话它会挂满那 17 秒 ⇒ 3 秒超时必然红。
 *   ⚠️ 第一版只放了 600 字(≈1.3 秒)⇒ 用户点击时流**早就放完了**
 *     ⇒ "正在生成"的指示早就不在了 ⇒ 那条断言**空跑**
 *     (它恒绿, 与产品有没有修无关) ——
 *     这就是"窗口太短 ⇒ 断言测不到它要测的东西"的现场。
 */
const FILLER = '答'.repeat(12000)

/** 本文件造出来的会话 id —— 收尾时全删。 */
const createdConversations: string[] = []

/** 会话条目 (X Conversations 的 li)。 */
function convItems(page: Page) {
  return page.locator('.ant-conversations-item')
}

/** 画布（antd Content 上的 .view-enter）—— 断言必须限定在它里面。 */
function canvas(page: Page) {
  return page.locator('.view-enter')
}

/** 打开设置页 (会话列表在设置页的「会话」组里)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await openSettings(page)
  await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
}

/**
 * ⭐⭐⭐ 自己发 SSE 帧, 替掉真后端的 /api/chat。
 *
 * 只按 pathname 判（见文件头）—— glob 会误伤 vite 的源码模块。
 */
async function stubChatStream(page: Page): Promise<void> {
  const frames = [
    { type: 'token', content: `${MARKER_HEAD} ` },
    { type: 'token', content: `${FILLER} ${MARKER_TAIL}` },
  ]
  const body = frames.map((f) => `data: ${JSON.stringify(f)}\n\n`).join('')
  await page.route(
    (url) => url.pathname === '/api/chat',
    async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        body,
      })
    },
  )
}

/** 新建一条会话并重命名 —— 返回它的标题（后端里也确实有这一行）。 */
async function createConversation(page: Page, title: string): Promise<void> {
  await page.getByRole('button', { name: /新建会话/ }).click()
  // ⭐ 2026-12-15: 新建后 onOpened 切回标准 RAG 知识库画布 ⇒ 回设置页操作列表
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
  await openSettings(page)
  await expect(convItems(page).first()).toBeVisible({ timeout: 20_000 })

  const item = convItems(page).first()
  await item.locator('.ant-conversations-menu-icon').click()
  const menuItem = page.getByRole('menuitem', { name: /重命名/ })
  await expect(menuItem, '会话菜单里没有「重命名」').toBeVisible({ timeout: 10_000 })
  await menuItem.click()

  const dialog = page.getByRole('dialog', { name: '重命名会话' })
  await expect(dialog).toBeVisible({ timeout: 10_000 })
  await dialog.getByPlaceholder('输入新的会话名').fill(title)
  await dialog.getByRole('button', { name: /保\s*存/ }).click()
  await expect(dialog).toBeHidden({ timeout: 15_000 })
  await expect(convItems(page).filter({ hasText: title }).first()).toBeVisible({ timeout: 15_000 })
}

/**
 * 点设置页会话列表里的某条会话（**真实点击** —— 本文件守的就是这一下）。
 * 选中后 onOpened 自动切回标准 RAG 知识库画布。
 */
async function pickConversation(page: Page, title: string): Promise<void> {
  if (!(await page.getByTestId('sidebar-embedded').isVisible().catch(() => false))) {
    await openSettings(page)
  }
  await convItems(page).filter({ hasText: title }).first().click()
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
}

test.describe('会话生命周期 · 切走即中止（浏览器级 · 8-V）', () => {
  test.afterAll(async ({ request }) => {
    for (const id of createdConversations.splice(0)) {
      const ok = await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      if (!ok) console.warn(`[conversationLifecycle] 删会话 ${id} 失败`)
    }
  })

  test('⭐⭐⭐ 生成途中切到别的会话 ⇒ 字留在原会话, 且新会话不说谎', async ({
    page,
    request,
  }) => {
    // ---------- 夹具: 两条会话 ----------
    const titleA = `ZZ8V-A ${Date.now()}`
    const titleB = `ZZ8V-B ${Date.now()}`
    await openKnowledge(page)
    await createConversation(page, titleA)
    await createConversation(page, titleB)

    // 记下这两条会话的后端 id（收尾要删）
    const list = await apiGet<{ conversations: { id: string; title: string }[] }>(
      request,
      '/api/conversations?limit=50&offset=0',
    )
    for (const c of list.conversations ?? []) {
      if (c.title === titleA || c.title === titleB) createdConversations.push(c.id)
    }

    // ---------- 拦掉 /api/chat, 自己发帧 ----------
    await stubChatStream(page)

    // ---------- 在 A 上发一条 ----------
    await pickConversation(page, titleA)
    const input = page.getByPlaceholder('输入您的问题...')
    await input.fill('8-V 夹具: 这一轮会长一点')
    await input.press('Enter')

    // ---------- 第一段到了 ⇒ 这一轮真的开始了 ----------
    await expect(
      canvas(page),
      '第一段都没出现 ⇒ 夹具没生效, 后面无从谈起',
    ).toContainText(MARKER_HEAD, { timeout: 30_000 })

    // ⭐ 正对照: 流**真的**在跑（全局的"正在生成"指示）
    await expect(
      page.getByTestId('msgdock-streaming'),
      '这一轮明明在生成, 却没有任何"正在生成"的指示 ⇒ 夹具只到了一半',
    ).toBeVisible({ timeout: 15_000 })

    // ---------- ⭐ 生成途中, 真实点击切到 B ----------
    await pickConversation(page, titleB)

    // ① 新会话不许说谎: 这一轮必须**立刻**结束, 不该还显示"正在生成"
    //    (切走 = 放弃这一轮 ⇒ 中止它是唯一诚实的语义)
    //    ⚠️ 超时取 **3 秒**（不是 20 秒）: 这一轮的字要放 ~17 秒
    //      ⇒ 没修的话这个指示会挂满 17 秒 ⇒ 3 秒超时必然红;
    //      修好了它几十毫秒就没了 ⇒ 3 秒足够宽松。
    //      (超时给大了就**测不到**"立刻"这件事 —— 那才是这条断言的全部意义。)
    await expect(
      page.getByTestId('msgdock-streaming'),
      '切到别的会话后, 新会话还在显示"正在生成" ⇒ 界面在说一件没发生在那条会话上的事',
    ).toHaveCount(0, { timeout: 3_000 })

    // ② 字不许落进 B
    //    ⚠️ 否定断言**必须带超时**: 那半段字是**慢慢**放出来的
    //      ⇒ 立刻判等于"还没来得及发生"⇒ 恒绿 = 空跑。
    //
    // ⭐⭐⭐ 诚实标注: **这条不是承重墙**, 承重墙是上面 ①。
    //   实测(8-V 手工变红自证): 只把"落点"改回"当前选中会话"(不动中止) ⇒ 本条**仍绿**;
    //   只把"中止"去掉 ⇒ 本条**仍绿**(冲回的字按闭包捕获仍落在原会话);
    //   两条**一起**坏(8-V 的原始缺陷形态) ⇒ ① 先红, ② 根本没轮到。
    //   ⇒ 原因: **中止发生在切换之前** ⇒ 冲回的字必然落在原会话
    //     ⇒ 落点归属在浏览器层**原理上就观察不到**。
    //   ⇒ 落点由 vitest 层守(那条"迟到 token"用例), 浏览器层守"中止"。
    //   ⇒ 本条保留: 它是**内容污染**的兜底断言, 只是不承重。
    await expect(
      canvas(page),
      '这一轮后半段的字落进了**别的会话** ⇒ 内容污染（A 的答案写进了 B）',
    ).not.toContainText(MARKER_TAIL, { timeout: 3_000 })

    // ⭐ 正对照: 点击**真的**把当前会话换成了 B。
    //   缺这一步的话, 上面 ①② 断言量的可能是"根本没切过去"的 A ——
    //   那两条断言就成了**空跑**(恒绿, 与产品有没有修无关)。
    //   ⭐ 2026-12-15: 会话列表在设置页 ⇒ 进设置页核对活跃项。
    await openSettings(page)
    await expect(
      convItems(page).filter({ hasText: titleB }).first(),
      '点了 B 但 B 没成为当前会话 ⇒ 后面那些断言量的不是 B',
    ).toHaveClass(/ant-conversations-item-active/, { timeout: 10_000 })

    // ---------- 切回 A: 答案不许丢 ----------
    await pickConversation(page, titleA)
    await expect(
      canvas(page),
      '切回原会话后, 这一轮的字不见了 ⇒ 用户已经看见过的半个回答被丢掉',
    ).toContainText(MARKER_TAIL, { timeout: 30_000 })
  })

  test('⭐⭐ 删掉一条会话 ⇒ 它从列表里消失, 后端也没了（删除语义的前端一半）', async ({
    page,
    request,
  }) => {
    const title = `ZZ8V-待删 ${Date.now()}`
    await openKnowledge(page)
    await createConversation(page, title)

    const before = await convItems(page).count()
    const target = convItems(page).filter({ hasText: title }).first()
    await target.locator('.ant-conversations-menu-icon').click()
    const del = page.getByRole('menuitem', { name: /删除/ })
    await expect(del, '会话菜单里没有「删除」').toBeVisible({ timeout: 10_000 })
    await del.click()

    await expect(convItems(page)).toHaveCount(before - 1, { timeout: 20_000 })
    await expect(convItems(page).filter({ hasText: title })).toHaveCount(0, { timeout: 10_000 })

    // 后端也真的没了（第二个独立来源）
    const server = await apiGet<{ conversations: { title: string }[] }>(
      request,
      '/api/conversations?limit=50&offset=0',
    )
    expect(
      (server.conversations ?? []).map((c) => c.title),
      '界面删了, 后端还留着这条会话',
    ).not.toContain(title)
  })
})
