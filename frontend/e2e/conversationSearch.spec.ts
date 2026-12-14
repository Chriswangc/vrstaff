/**
 * ============================================================
 * conversationSearch.spec.ts — 会话搜索必须**跨页**（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份 (2026-10-30 批次 8-K):
 *   侧栏搜索框写「搜索历史会话」⇒ 用户读作**我能搜到我所有的会话**。
 *   而旧实现是**前端**对**已加载的那一页**(≤50)做的客户端过滤
 *   ⇒ 排在第一页之外的会话**根本搜不到** ⇒ 用户以为对话丢了。
 *   ⭐ 而且这件事是**全无声**的: 8-K 探针实测 (backend/tests/zzprobe_search.py):
 *     · 带 `?q=` 的请求 HTTP 200, 返回**同样** 50 行、**同样** total
 *       ⇒ 后端**完全不认识**搜索参数(FastAPI 静默忽略未知参数);
 *     · 前端又只在自己那页里筛 ⇒ 用户只看到"搜了没结果", **没有任何报错**。
 *
 * ⭐⭐⭐ 夹具为什么必须**超过一页**:
 *   只有目标会话排在**第一页之外**时, "搜不搜得到"才会分叉
 *   ⇒ 不造够数据, 用例**碰不到它要守的性质**(会恒绿)。
 *   ⇒ 办法: **先造目标**(它会是最旧的一条), **再**造 60 条更新的 ⇒ 把它挤到第二页。
 *
 * ⚠️ 断言纪律:
 *   · 锚点用**本 spec 自己的夹具标题**(不是业务文案);
 *   · 数字**不写死**: 基准是"翻完所有页、标题含关键词的条数"
 *     (与界面**两个独立来源**, 不是拿后端返回的同一个数当期望值);
 *   · 夹具必须**收尾删掉** —— 60 条填充会话会挤掉同分片后面用例的列表。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { openSettings } from './nav'
import { apiGet, apiPost, apiDelete } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 300_000 })

/** 目标会话标题里的关键词 —— 本 spec 自己的夹具标记, 不是业务文案。 */
const KEYWORD = 'zz-search-target'

/** 填充会话的标题前缀 —— 与 KEYWORD **不重叠**(否则命中数会被算错)。 */
const FILLER_PREFIX = 'e2e-search-filler'

/** 填充条数: 必须 > 一页(50) ⇒ 才能把目标挤到第一页之外。 */
const FILLERS = 60

const PAGE_SIZE = 50

interface ConversationRow {
  id: string
  title: string
  owner_id?: string
}

/** 打开设置页 (会话列表与搜索框在设置页的「会话」组里)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await openSettings(page)
  await expect(page.getByTestId('sidebar-embedded')).toBeVisible({ timeout: 15_000 })
}

/** 搜索框。 */
function searchBox(page: Page) {
  return page.getByPlaceholder('搜索历史会话')
}

/**
 * ⭐⭐ 翻完所有页, **独立**数出"标题含关键词"的真实条数。
 *
 * 为什么不能直接用接口带的 `total`:
 *   那样就成了"界面显示后端说它显示的那个数" ⇒ **断言自己** ⇒ 恒绿。
 */
async function countHitsAcrossPages(request: APIRequestContext, keyword: string): Promise<number> {
  let offset = 0
  let total = Number.POSITIVE_INFINITY
  let hits = 0
  while (offset < total) {
    const body = await apiGet<{ conversations: ConversationRow[]; total: number }>(
      request,
      `/api/conversations?limit=${PAGE_SIZE}&offset=${offset}`,
    )
    total = body.total ?? 0
    const rows = body.conversations ?? []
    hits += rows.filter((c) => c.title?.includes(keyword)).length
    if (rows.length === 0) break
    offset += rows.length
  }
  return hits
}

/** ⭐⭐⭐ 造夹具: **先**造目标(最旧), **再**造 60 条更新的 ⇒ 目标落到第一页之外。 */
async function buildFixture(request: APIRequestContext): Promise<{
  targetId: string
  created: string[]
}> {
  const created: string[] = []

  // ---------- 1. 目标(带关键词) —— 它会变成**最旧**的一条 ----------
  const target = await apiPost<{ id: string }>(request, '/api/conversations', {
    title: `${KEYWORD}-目标会话`,
  })
  created.push(target.id)

  // ---------- 2. 60 条更新的填充 ⇒ 把目标挤到第一页之外 ----------
  for (let i = 0; i < FILLERS; i++) {
    const body = await apiPost<{ id: string }>(request, '/api/conversations', {
      title: `${FILLER_PREFIX}-${i}-${Date.now()}`,
    })
    created.push(body.id)
  }

  return { targetId: target.id, created }
}

/** ⭐ 断言"目标**确实不在第一页里**"(否则这条用例碰不到它要守的性质)。 */
async function assertTargetIsBeyondFirstPage(
  request: APIRequestContext,
  id: string,
): Promise<void> {
  const first = await apiGet<{ conversations: ConversationRow[] }>(
    request,
    `/api/conversations?limit=${PAGE_SIZE}&offset=0`,
  )
  const inFirstPage = (first.conversations ?? []).some((c) => c.id === id)
  expect(
    inFirstPage,
    '前置校验失败 —— 目标还在第一页里 ⇒ 用例碰不到"跨页"这个性质',
  ).toBe(false)
}

/** 「我的会话 (N)」分组标题里的数字。 */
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

test.describe('会话搜索 · 必须跨页（浏览器级）', () => {
  test('⭐⭐⭐ 目标会话排在**第一页之外**时, 搜它**搜得到**(括号里写的是命中数)', async ({
    page,
    request,
  }) => {
    const { targetId, created } = await buildFixture(request)

    try {
      // ---------- 1. 前置校验: 目标确实在第一页之外 ----------
      await assertTargetIsBeyondFirstPage(request, targetId)

      // ---------- 2. 两个独立来源: 界面 vs 翻完所有页数出来的命中数 ----------
      const trueHits = await countHitsAcrossPages(request, KEYWORD)
      expect(trueHits, '夹具没造出命中会话 ⇒ 用例无从谈起').toBeGreaterThan(0)

      // ---------- 3. 打开左栏并搜索 ----------
      await openKnowledge(page)
      const search = searchBox(page)
      await expect(search, '左栏没有搜索框').toBeVisible({ timeout: 15_000 })
      await search.fill(KEYWORD)

      // ---------- 4. ⭐⭐⭐ 核心: 目标**必须出现在列表里** ----------
      await expect(
        page.locator('.ant-conversations-item').filter({ hasText: KEYWORD }).first(),
        '搜不到第一页之外的那条会话 —— 用户以为对话丢了(后端返回的仍是未过滤的第一页)',
      ).toBeVisible({ timeout: 30_000 })

      // ---------- 5. 分组括号里写的是**命中数**(不是总数、不是第一页条数) ----------
      const shown = await readMineCount(page)
      expect(
        shown,
        `侧栏写的是 ${shown}, 而实际命中 ${trueHits} 条 —— 显示与实际不符`,
      ).toBe(trueHits)
      expect(shown, '括号里写的是总数而不是命中数').not.toBe(FILLERS)
    } finally {
      // ---------- 6. 收尾: 夹具必须删掉(否则挤掉同分片后面用例的列表) ----------
      for (const id of created) {
        await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      }
    }
  })

  test('⭐⭐ 搜不到时显示「无匹配结果」而不是「暂无历史会话」', async ({ page, request }) => {
    const { created } = await buildFixture(request)

    try {
      await openKnowledge(page)
      const search = searchBox(page)
      await expect(search, '左栏没有搜索框').toBeVisible({ timeout: 15_000 })

      // 一个**一定不存在**的关键词(夹具前缀都不是它)
      await search.fill('zz-绝对不存在的关键词-zz')

      await expect(
        page.getByText('无匹配结果'),
        '搜不到时界面写的是别的空态 —— 用户读作"我的会话全没了"',
      ).toBeVisible({ timeout: 30_000 })
      await expect(
        page.getByText('暂无历史会话'),
        '搜不到时写「暂无历史会话」⇒ 用户读作"我的会话全没了"',
      ).toBeHidden()
    } finally {
      for (const id of created) {
        await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      }
    }
  })

  test('⭐⭐⭐ 搜索的服务端重载**不能抹掉本地草稿**(G-13)', async ({ page, request }) => {
    const { created } = await buildFixture(request)

    try {
      await openKnowledge(page)

      // ---------- 1. 点「新建会话」⇒ 造一条**本地草稿**(后端还没这一行) ----------
      // ⭐ 2026-12-15: 新建后自动切回对话画布 ⇒ 回设置页看会话列表
      await page.getByRole('button', { name: /新建会话/ }).click()
      await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
      await openSettings(page)
      const draft = page.locator('.ant-conversations-item').filter({ hasText: '新对话' }).first()
      await expect(draft, '本地草稿没出现在列表里 —— 夹具没造出来').toBeVisible({ timeout: 20_000 })

      // ---------- 2. 搜索一个**只匹配草稿**的词 ----------
      //   ⚠️ '新对话' 是草稿的默认标题; e2e 造出来的会话**都带显式标题**
      //   ⇒ 不会撞上 ⇒ 命中的只有这一条草稿。
      const search = searchBox(page)
      await expect(search, '左栏没有搜索框').toBeVisible({ timeout: 15_000 })
      await search.fill('新对话')

      // ---------- 3. ⭐ 前置校验: 服务端重载**确实发生了** ----------
      //   填充会话**不匹配**关键词 ⇒ 重载后它们必须从列表里消失。
      //   ⇒ 这一条同时证明"重载真的跑了" ⇒ 后面的断言不是恒绿。
      await expect(
        page.locator('.ant-conversations-item').filter({ hasText: FILLER_PREFIX }).first(),
        '填充会话还在列表里 ⇒ 服务端重载没发生 ⇒ 后面的断言碰不到它要守的性质',
      ).toBeHidden({ timeout: 30_000 })

      // ---------- 4. ⭐⭐⭐ 核心: 草稿**必须还在** ----------
      await expect(
        draft,
        '搜索把本地草稿会话抹掉了 —— 正在流式输出的提问与回答会一起消失',
      ).toBeVisible({ timeout: 30_000 })
    } finally {
      for (const id of created) {
        await apiDelete(request, `/api/conversations/${encodeURIComponent(id)}`)
      }
    }
  })
})
