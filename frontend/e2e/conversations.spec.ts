/**
 * ============================================================
 * conversations.spec.ts — 知识库 · 左栏会话组（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   2026-10-29 双模块 IA 重塑把会话历史从对话页的左栏**搬进应用左栏**,
 *   这块界面是新的挂载点 (shell/ConversationRailGroup.tsx), 而:
 *     · e2e 里没有任何一条用例点过「新建会话」「重命名」「删除」
 *     · ConversationRailGroup 这个组件名在 tests/ 与 e2e/ 里都是零引用
 *   ⇒ 会话组的**生命周期**(建 / 改名 / 删 / 搜 / 跨模块还在不在)一条都没人守。
 *
 * ⚠️ 与既有 chat.spec.ts 的分工:
 *   chat.spec.ts 守的是"**问答链路**"(首轮问答 / 落库 / 切视图不丢),
 *   但它整组按检索能力 skip —— 在本机(读不出 bge-m3 权重)它一条都不跑。
 *   本文件守的是**会话列表本身**: 不依赖向量检索, 于是它在任何环境都跑。
 *
 * ⚠️ 断言纪律:
 *   · 分组标题里的计数 ↔ 实际条目数, 两个来源交叉核对
 *   · 改名/删除后**回后端核对**, 不是只看界面消失
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 120_000 })

interface ConversationItem {
  id: string
  title: string
  message_count?: number
  owner_id?: string
  pinned?: boolean
}

/** 打开知识库模块 (会话列表在左栏「会话」分组里 = 对话管理)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoModule(page, 'knowledge')
  await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
}

/** 会话条目 (X Conversations 的 li)。 */
function convItems(page: Page) {
  return page.locator('.ant-conversations-item')
}

/** 后端会话列表 (真相源)。 */
async function apiConversations(request: APIRequestContext): Promise<ConversationItem[]> {
  const data = await apiGet<{ conversations: ConversationItem[] }>(
    request,
    '/api/conversations?limit=50&offset=0',
  )
  return data.conversations ?? []
}

/**
 * ⭐⭐⭐ 8-H: **翻完所有页**数一遍"我名下"的真实条数。
 *
 * 为什么不能直接用接口给的 `mine_count`:
 *   那样就成了"界面显示后端说它显示的那个数" ⇒ **断言自己** ⇒ 恒绿。
 * ⇒ 这里**独立**地把每一页的行数加起来数一遍 ⇒ 真正独立的第二个来源。
 *
 * ⚠️ 必须翻完所有页: 第一页只有 50 条, 而侧栏的括号写的是**总数**。
 */
async function countMineAcrossPages(
  request: APIRequestContext,
  me: string,
): Promise<number> {
  const PAGE = 50
  let offset = 0
  let total = Number.POSITIVE_INFINITY
  let mine = 0
  while (offset < total) {
    const body = await apiGet<{ conversations: ConversationItem[]; total: number }>(
      request,
      `/api/conversations?limit=${PAGE}&offset=${offset}`,
    )
    total = body.total ?? 0
    const rows = body.conversations ?? []
    // 归属口径与产品一致: **缺省即自己**(owner_id 为空也算自己的)
    mine += rows.filter((c) => !c.owner_id || c.owner_id === me).length
    if (rows.length === 0) break
    offset += rows.length
  }
  return mine
}

/** 新建一个会话并等它出现在列表里, 返回它的标题。 */
async function createConversation(page: Page, title: string): Promise<void> {
  const before = await convItems(page).count()
  await page.getByRole('button', { name: /新建会话/ }).click()
  // ⭐ 2026-12-15: 新建后 onOpened 切回默认主画布 (知识问答); 会话列表仍在左栏
  await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
  await expect(convItems(page)).toHaveCount(before + 1, { timeout: 20_000 })
  // 新会话默认标题是占位名; 重命名到目标标题
  await renameFirst(page, title)
}

/** 重命名第一条会话。 */
async function renameFirst(page: Page, title: string): Promise<void> {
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
}

test.describe('会话组 · 生命周期（浏览器级）', () => {
  test('⭐ 新建会话 → 回到对话画布, 左栏列表里也多了这一条且活跃', async ({ page }) => {
    await openKnowledge(page)
    const before = await convItems(page).count()

    await page.getByRole('button', { name: /新建会话/ }).click()
    // ⭐ 新建后自动切回默认主画布 (知识问答, 会话本体在对话页)
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    // ⭐ 左栏会话列表: 多了一条, 且新建的是当前活跃会话
    await expect(convItems(page)).toHaveCount(before + 1, { timeout: 20_000 })
    await expect(convItems(page).first()).toHaveClass(/ant-conversations-item-active/, {
      timeout: 10_000,
    })
  })

  test('⭐ 重命名 → 列表更新, 刷新后仍是新名字(后端真的改了)', async ({
    page,
    request,
  }) => {
    await openKnowledge(page)
    const title = `E2E 会话 ${Date.now()}`
    await createConversation(page, title)

    await expect(convItems(page).first()).toContainText(title, { timeout: 15_000 })

    // ⭐ 第二个独立来源: 后端会话表
    const server = await apiConversations(request)
    expect(
      server.map((c) => c.title),
      '后端没有这条会话, 或标题没改过来',
    ).toContain(title)

    // 刷新后还在(且名字没丢) —— 只改界面不改后端的话, 刷新就会打回原形
    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
    await expect(convItems(page).filter({ hasText: title }).first()).toBeVisible({
      timeout: 20_000,
    })
  })

  test('⭐ 删除自己的会话 → 从列表消失, 后端也没了', async ({ page, request }) => {
    await openKnowledge(page)
    const title = `E2E 待删 ${Date.now()}`
    await createConversation(page, title)
    await expect(convItems(page).filter({ hasText: title }).first()).toBeVisible({ timeout: 15_000 })

    const before = await convItems(page).count()
    const target = convItems(page).filter({ hasText: title }).first()
    await target.locator('.ant-conversations-menu-icon').click()
    const del = page.getByRole('menuitem', { name: /删除/ })
    await expect(del, '会话菜单里没有「删除」').toBeVisible({ timeout: 10_000 })
    await del.click()

    // 自己的会话是直接删的(不弹确认) —— 他人会话才有二次确认
    await expect(convItems(page)).toHaveCount(before - 1, { timeout: 20_000 })
    await expect(convItems(page).filter({ hasText: title })).toHaveCount(0, { timeout: 10_000 })

    // 后端也真的没了
    const server = await apiConversations(request)
    expect(server.map((c) => c.title), '后端还留着这条会话').not.toContain(title)
  })

  test('⭐ 搜索框能过滤会话', async ({ page }) => {
    await openKnowledge(page)
    const marker = `E2E 搜索 ${Date.now()}`
    await createConversation(page, marker)
    await expect(convItems(page).filter({ hasText: marker }).first()).toBeVisible({ timeout: 15_000 })

    const search = page.getByPlaceholder('搜索历史会话')
    await search.fill('这个字符串不可能命中任何会话')
    await expect(convItems(page)).toHaveCount(0, { timeout: 15_000 })

    await search.fill(marker)
    await expect(convItems(page).filter({ hasText: marker })).toHaveCount(1, { timeout: 15_000 })
  })

  test('⭐ 分组标题里的计数与后端一致(两个独立来源交叉核对)', async ({ page, request }) => {
    await openKnowledge(page)
    const title = `E2E 计数 ${Date.now()}`
    await createConversation(page, title)

    // ⭐⭐⭐ 必须**先刷新**再读计数 (2026-10-29 批次 8-G 收官时实测):
    //   侧栏那个计数是「**已加载的那一页 + 本地草稿**」算出来的,
    //   而后端接口给的是「**第一页**」——
    //   ⭐⭐ 这两个是**不同的窗口**, 直接拿来比 = 拿两个不同的集合当同一个集合比:
    //     · 本地草稿(改名前根本没落库)在前端算一条, 在后端那一页里可能压根没有;
    //     · 条数超过一页时, 前端那一页与后端那一页根本不是同一批行。
    //   ⇒ 刷新的作用是**把窗口对齐**: 刷新后前端那一页就是后端刚返回的那一页。
    //   ⇒ 顺带把"刷新后仍在"也变成了这条断言的一部分(双保险)。
    //   ⚠️ 这条断言在"只跑本文件"时绿、在"分片 1"里红过 —— 根因就是窗口没对齐,
    //     而**不是**产品把计数算错了(实测 4 种组合下都能复现为绿)。
    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
    // 等**自己那条**出现 ⇒ 既证明列表加载完了, 也证明这条会话真的落库了
    await expect(convItems(page).filter({ hasText: title }).first()).toBeVisible({ timeout: 20_000 })

    // 分组标题形如 "我的会话 (N)" —— N 必须等于**我名下的会话总条数**。
    // ⚠️ 不要用 DOM 去找"这一组里的条目"(X Conversations 的分组结构会变),
    //   而后端返回 owner_id ⇒ 按归属人算, 两个独立来源交叉核对。
    const group = page.locator('.conv-group-title').filter({ hasText: '我的会话' })
    await expect(group).toBeVisible({ timeout: 15_000 })

    const me = await page.evaluate(
      () => JSON.parse(localStorage.getItem('vrstaff_user') || '{}').id as string,
    )
    const server = await apiConversations(request)
    // ⭐⭐⭐ 8-H: 侧栏的括号写的是**总数**(不是第一页的条数) ⇒ 比较基准也必须是总数。
    //   而总数要**独立**数出来(翻完所有页), 不能直接用接口给的 mine_count ——
    //   用它就成了"界面显示后端说它显示的那个数" ⇒ 断言自己 ⇒ 恒绿。
    const trueMine = await countMineAcrossPages(request, me)

    // ⭐⭐ 8-W: 标题里的计数是**异步到位**的 (会话列表回来之后才写进去) ——
    //   读一次就判会拿到中间的「我的会话 (0)」⇒ **假红**。
    //   ⇒ 用会**重试**的 poll 判; 失败时 Playwright 会把两边的数字都打出来。
    let shown = -1
    try {
      await expect
        .poll(
          async () => {
            const t = (await group.innerText()) || ''
            const n = Number(t.match(/\((\d+)\)/)?.[1])
            shown = Number.isNaN(n) ? -1 : n
            return shown
          },
          { timeout: 20_000 },
        )
        .toBe(trueMine)
    } catch (e) {
      // ⭐⭐ 失败时必须**说出差在哪** (2026-10-29 批次 8-G 收官时踩到):
      //   只写"51 vs 50"根本猜不出差在哪; 失败信息里带上**两边的原始数字**。
      throw new Error(
        [
          '分组计数与后端对不上。',
          `界面显示=${shown} / 翻完所有页数出来的"我名下"=${trueMine} / 第一页里我名下的=${server.filter((c) => !c.owner_id || c.owner_id === me).length}`,
          `localStorage.vrstaff_user.id=${JSON.stringify(me)}`,
          `后端逐行 owner_id=${JSON.stringify(server.map((c) => ({ t: c.title, o: c.owner_id })))}`,
          `界面侧栏条目=${JSON.stringify(await convItems(page).allInnerTexts())}`,
        ].join('\n'),
      )
    }
  })

  test('⭐⭐ 置顶会话排最前 + 刷新后保留; 取消置顶按 updated_at 落回', async ({
    page,
    request,
  }) => {
    await openKnowledge(page)
    const stamp = Date.now()
    const titleA = `E2E 置顶 A ${stamp}`
    const titleB = `E2E 置顶 B ${stamp}`
    // A 先建（较旧），B 后建（最新）—— 不置顶时 B 应排在 A 前
    await createConversation(page, titleA)
    await createConversation(page, titleB)
    await expect(convItems(page).filter({ hasText: titleB }).first()).toBeVisible({ timeout: 15_000 })

    // 置顶较旧的 A
    const targetA = convItems(page).filter({ hasText: titleA }).first()
    await targetA.locator('.ant-conversations-menu-icon').click()
    const pinItem = page.getByRole('menuitem', { name: /置顶/ })
    await expect(pinItem, '会话菜单里没有「置顶」').toBeVisible({ timeout: 10_000 })
    await pinItem.click()

    // 界面: A 排最前且带置顶徽标
    await expect(convItems(page).first()).toContainText(titleA, { timeout: 15_000 })
    await expect(
      convItems(page).first().getByTestId('conversation-pin-badge'),
      '置顶会话没有置顶徽标',
    ).toBeVisible()

    // 后端: 真相源里 pinned=true
    const serverAfterPin = await apiConversations(request)
    const rowA = serverAfterPin.find((c) => c.title === titleA)
    expect(rowA, '后端没有这条会话').toBeTruthy()
    expect(rowA!.pinned, '后端 pinned 没落库').toBe(true)

    // 刷新后仍排最前 + 徽标还在（持久化, 不是前端乐观态）
    await page.reload()
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
    await expect(convItems(page).first()).toContainText(titleA, { timeout: 20_000 })
    await expect(convItems(page).first().getByTestId('conversation-pin-badge')).toBeVisible()

    // 取消置顶 → A 按 updated_at 落回 B 之后（B 更新）
    await convItems(page).first().locator('.ant-conversations-menu-icon').click()
    const unpinItem = page.getByRole('menuitem', { name: /取消置顶/ })
    await expect(unpinItem, '置顶会话菜单里没有「取消置顶」').toBeVisible({ timeout: 10_000 })
    await unpinItem.click()
    await expect(convItems(page).first()).toContainText(titleB, { timeout: 15_000 })
    await expect(
      convItems(page).first().getByTestId('conversation-pin-badge'),
    ).toHaveCount(0)

    const serverAfterUnpin = await apiConversations(request)
    expect(
      serverAfterUnpin.find((c) => c.title === titleA)?.pinned,
      '后端 pinned 没取消',
    ).toBe(false)
  })

  test('⭐ 切到虚拟员工再切回知识库 → 会话列表还在(不丢不重)', async ({ page }) => {
    await openKnowledge(page)
    const title = `E2E 跨模块 ${Date.now()}`
    await createConversation(page, title)
    const before = await convItems(page).count()

    await gotoModule(page, 'workforce')
    await expect(page.getByTestId('sidebar-embedded')).toHaveCount(0)

    await gotoModule(page, 'knowledge')
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
    await expect(convItems(page)).toHaveCount(before, { timeout: 20_000 })
    await expect(convItems(page).filter({ hasText: title }).first()).toBeVisible({ timeout: 15_000 })
  })
})

test.describe('会话组 · 收尾（浏览器级）', () => {
  test('收尾: 删掉本文件造出来的会话', async ({ page, request }) => {
    await openKnowledge(page)
    const mine = await apiConversations(request)
    const probes = mine.filter((c) => c.title.startsWith('E2E '))
    for (const conv of probes) {
      const item = convItems(page).filter({ hasText: conv.title }).first()
      if ((await item.count()) === 0) continue
      await item.locator('.ant-conversations-menu-icon').click()
      const del = page.getByRole('menuitem', { name: /删除/ })
      await expect(del).toBeVisible({ timeout: 10_000 })
      await del.click()
      await expect(convItems(page).filter({ hasText: conv.title })).toHaveCount(0, { timeout: 15_000 })
    }
    const left = (await apiConversations(request)).filter((c) => c.title.startsWith('E2E '))
    expect(left.map((c) => c.title), '还有探针会话残留').toEqual([])
  })
})
