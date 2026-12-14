/**
 * ============================================================
 * sidebarCount.spec.ts — 知识库 · 左栏会话分组的计数（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份 (2026-10-30 批次 8-H):
 *   侧栏分组标题写「我的会话 (N)」⇒ 用户读作**我名下有多少条会话**。
 *   而 8-H 实测发现: N 算的是「**已加载的那一页**」
 *   ⇒ 用户有 71 条会话时侧栏写 (50) ⇒ **显示与实际不符**。
 *
 *   ⭐ 而且前端**自己算不出来**:
 *     · admin 的 `total` 是**全部可见行数**(含别人的), 不是"我的";
 *     · 普通用户的 `total` 只算严格自己的, 而产品口径是「缺省即自己」。
 *   ⇒ 只能让后端给按归属分组的 total(mine_count / others_count)。
 *
 * ⭐⭐ 为什么**必须造超过一页**的会话:
 *   只有会话数 > 50(分页上限)时, "第一页的条数"与"总数"才会分叉
 *   ⇒ 不造够数据, 这条用例**根本碰不到它要守的那条性质**
 *   (这正是本仓库反复踩的坑: 守卫钉住了机制, 碰不到效果)。
 *
 * ⚠️ 断言纪律:
 *   · 数字**不写死** —— 隔离后端里还有别的用例留下的会话
 *     ⇒ 基准是「**翻完所有页独立数出来的**我名下条数」(两个独立来源);
 *   · 断言"**看不见**"而不是"不存在";
 *   · 造出来的夹具必须**收尾删掉**。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { openSettings } from './nav'
import { apiGet, apiPost, apiDelete } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

/** 本文件专用前缀 —— 与 conversations.spec.ts 的 "E2E " 分开, 收尾互不误伤。 */
const PREFIX = 'e2e-count-'
/** ⭐ 必须 > 分页上限 50, 否则第一页装得下全部 ⇒ 测不到"总数 vs 第一页"的分叉。 */
const FIXTURE_COUNT = 60
const PAGE_SIZE = 50

interface ConversationRow {
  id: string
  title: string
  owner_id?: string
}

/** 打开设置页 (会话列表在设置页的「会话」组里)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await openSettings(page)
  await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
}

/** ⭐⭐ 翻完所有页, **独立**数出"我名下"的真实条数。 */
async function countMineAcrossPages(
  request: APIRequestContext,
  me: string,
): Promise<number> {
  let offset = 0
  let total = Number.POSITIVE_INFINITY
  let mine = 0
  while (offset < total) {
    const body = await apiGet<{ conversations: ConversationRow[]; total: number }>(
      request,
      `/api/conversations?limit=${PAGE_SIZE}&offset=${offset}`,
    )
    total = body.total ?? 0
    const rows = body.conversations ?? []
    mine += rows.filter((c) => !c.owner_id || c.owner_id === me).length
    if (rows.length === 0) break
    offset += rows.length
  }
  return mine
}

/** 侧栏「我的会话」分组标题里的数字。 */
async function readMineCount(page: Page): Promise<number> {
  const group = page.locator('.conv-group-title').filter({ hasText: '我的会话' })
  await expect(group, '左栏没有「我的会话」分组标题').toBeVisible({ timeout: 20_000 })
  // ⭐⭐ 8-W: 标题里的计数是**异步到位**的 (会话列表回来之后才写进去) ——
  //   读一次就判会拿到中间的「我的会话 (0)」⇒ 假红。⇒ 用会重试的 poll。
  let n = -1
  await expect
    .poll(
      async () => {
        const text = (await group.innerText()) || ''
        const v = Number(text.match(/\((\d+)\)/)?.[1])
        n = Number.isNaN(v) ? -1 : v
        return n
      },
      { timeout: 20_000, message: '分组标题里一直没解析出计数' },
    )
    .toBeGreaterThanOrEqual(0)
  return n
}

/** 重命名**第一条**会话(新建的会话排在最前面)。 */
async function renameFirst(page: Page, title: string): Promise<void> {
  const item = page.locator('.ant-conversations-item').first()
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

test.describe('会话分组的计数 · 必须说真话（浏览器级）', () => {
  test('⭐⭐ 超过一页时, 「我的会话 (N)」写的是**总数**, 不是第一页的条数', async ({
    page,
    request,
  }) => {
    // ---------- 1. 造超过一页的夹具 ----------
    const created: string[] = []
    for (let i = 0; i < FIXTURE_COUNT; i++) {
      const body = await apiPost<{ id: string }>(
        request,
        '/api/conversations',
        { title: `${PREFIX}${i}-${Date.now()}` },
      )
      created.push(body.id)
    }

    try {
      // ---------- 2. 打开左栏 ----------
      await openKnowledge(page)

      // ---------- 3. 两个独立来源 ----------
      const me = await page.evaluate(
        () => JSON.parse(localStorage.getItem('vrstaff_user') || '{}').id as string,
      )
      const shown = await readMineCount(page)
      const trueMine = await countMineAcrossPages(request, me)

      // ---------- 4. 断言 ----------
      // ⭐ 前提校验: 这条用例**必须真的造出了超过一页的数据**
      //   (否则"总数 == 第一页条数", 断言会恒绿 ⇒ 测不到它要守的性质)
      expect(
        trueMine,
        '夹具没造够 —— 总数必须大于一页, 否则这条用例碰不到"总数 vs 第一页"的分叉',
      ).toBeGreaterThan(PAGE_SIZE)

      // ⭐ 核心: 界面写的必须是**总数**
      expect(
        shown,
        `侧栏写的是 ${shown}, 而我名下实际有 ${trueMine} 条 —— 显示与实际不符`,
      ).toBe(trueMine)

      // ⭐ 反向断言: 不能是"第一页的条数"(那正是修掉的那个错法)
      expect(shown, '侧栏写的还是第一页的条数').not.toBe(PAGE_SIZE)
    } finally {
      // ---------- 5. 收尾: 夹具必须删掉 ----------
      for (const id of created) {
        await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      }
    }
  })

  test('⭐⭐ 「还有更多」必须**说出口**(不能静默地把用户截断在第一页)', async ({
    page,
    request,
  }) => {
    const created: string[] = []
    for (let i = 0; i < FIXTURE_COUNT; i++) {
      const body = await apiPost<{ id: string }>(
        request,
        '/api/conversations',
        { title: `${PREFIX}hint-${i}-${Date.now()}` },
      )
      created.push(body.id)
    }

    try {
      await openKnowledge(page)

      // ⚠️ 旧实现只在 `!hasMore` 时显示"已加载全部 N 条" ⇒
      //   **还有更多的时候侧栏一个提示都没有** ⇒ 用户不知道要滚。
      const hint = page.getByTestId('conversation-pagination-hint')
      await expect(
        hint,
        '还有更多会话时侧栏没有"还有更多"的提示 —— 用户不知道自己被截断了',
      ).toBeVisible({ timeout: 20_000 })
      // ⭐⭐ 8-W: 改成会重试的断言
      await expect(hint, '提示里没有"向下滚动"这类指引').toContainText(/滚动|更多/, {
        timeout: 20_000,
      })
    } finally {
      for (const id of created) {
        await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      }
    }
  })

  /**
   * ⭐⭐⭐ G-7: 草稿「**转正**」的那一刻, 两份数必须**交接**上。
   *
   * 侧栏标题的数 = `后端 mine_count + 仍带草稿标记的条数`:
   *   · 点「新建会话」 ⇒ 这是一条**本地草稿**(后端还没这一行) ⇒ 计数 **+1**;
   *   · 改名 ⇒ 落库 ⇒ 后端从这一刻起**把它算进去**了, 而草稿标记被摘掉
   *     ⇒ 草稿数 −1 / 后端数 +1 ⇒ **净 0** ⇒ 计数必须**保持不变**。
   *
   * ⚠️ 没有这一步交接的话, 计数会**掉回原值** —— 用户新建一条会话、
   *   给它起了名字, 侧栏里的数字反而**变少了** ⇒ 又一处"显示与实际不符"。
   *
   * ⭐ 这条**必须走真实交互**(点按钮 + 开弹窗改名) —— store 层的逻辑
   *   由 vitest 守, 而"界面上的那个括号"只有浏览器里才看得见。
   */
  test('⭐⭐⭐ 新建会话(草稿) → 改名落库后, 计数**不能掉回原值**（G-7）', async ({
    page,
    request,
  }) => {
    const title = `${PREFIX}draft-${Date.now()}`
    const baselineTitle = `${PREFIX}baseline-${Date.now()}`
    let baselineId: string | null = null
    try {
      // ⭐⭐⭐ 8-Y: **前置必须自足** —— 这条用例以前依赖"同分片前面的 spec
      //   留下了至少一条会话", 于是**换一张分片表就会红**:
      //     · 8-X 时 sidebarCount 在**片 1**(前面是 shell) ⇒ 壳用例留下的会话
      //       让「我的会话」分组标题存在 ⇒ 绿;
      //     · 8-Y 把它挪到**片 6** ⇒ 前面是 docs / permissions / conversationSearch …
      //       而那些用例各自收尾把自己的会话删光 ⇒ **admin 名下 0 条会话**
      //       ⇒ antd `Conversations` 的 `groupable` **没有会话项就不渲染分组标题**
      //       ⇒ 读计数的那一步直接报「左栏没有「我的会话」分组标题」。
      //
      //   ⚠️ 差分实验把根因钉死了: 换端口**单跑整个 spec 文件**仍然红
      //     (⇒ 不是端口 / 不是环境), 而**产品逻辑是对的**
      //     (mineCount = serverMineCount + draftCount, 草稿落库后标记清掉 ⇒ 净 0)。
      //   ⇒ 红的是**用例的前置不自足**, 不是产品缺陷 ⇒ 修用例, 不动产品。
      //
      //   ⇒ 处置: 这条用例**自己造一条基线会话**, 用完删掉 ⇒ 与分片表无关。
      const baseline = await apiPost<{ id: string }>(request, '/api/conversations', {
        title: baselineTitle,
      })
      baselineId = baseline.id

      await openKnowledge(page)

      // 基线会话必须真的出现在左栏 ⇒ 分组标题才会存在
      await expect(
        page.locator('.ant-conversations-item').filter({ hasText: baselineTitle }),
        '基线会话没出现在左栏 ⇒ 这条用例的前置仍然不自足',
      ).toBeVisible({ timeout: 20_000 })

      const before = await readMineCount(page)

      // ---------- 1. 新建会话 ⇒ 这是一条**本地草稿**(后端还没这一行) ----------
      // ⭐ 2026-12-15: 新建后 onOpened 会切回标准 RAG 知识库画布
      //   ⇒ 要再看会话列表与计数, 需要回设置页。
      await page.getByRole('button', { name: /新建会话/ }).click()
      await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
      await openSettings(page)
      await expect(page.locator('.ant-conversations-item').first()).toBeVisible({ timeout: 20_000 })
      // ⭐ 草稿必须被计入 ⇒ 标题 +1
      await expect
        .poll(async () => readMineCount(page), { timeout: 20_000 })
        .toBe(before + 1)

      // ---------- 2. 改名 ⇒ 落库 ⇒ 草稿**转正**(后端从这一刻起算它) ----------
      await renameFirst(page, title)

      // ---------- 3. 计数必须**不变**(草稿数 −1, 后端数 +1 ⇒ 净 0) ----------
      await expect
        .poll(async () => readMineCount(page), { timeout: 20_000 })
        .toBe(before + 1)
    } finally {
      // ---------- 4. 收尾: 夹具必须删掉(否则同分片后面的用例会看到多出来的会话) ----------
      const body = await apiGet<{ conversations: { id: string; title: string }[] }>(
        request,
        '/api/conversations?limit=200&offset=0',
      )
      for (const row of body.conversations ?? []) {
        if (row.title === title) {
          await apiDelete(request, `/api/conversations/${encodeURIComponent(row.id)}`)
        }
      }
      // ⭐⭐ 8-Y: 基线会话也必须删掉 —— 它是这条用例**自己**造的夹具
      //   (不删 ⇒ 同分片后面的用例会看到多出来的会话 ⇒ 又是顺序依赖)
      if (baselineId) {
        await apiDelete(request, `/api/conversations/${encodeURIComponent(baselineId)}`)
      }
    }
  })
})
