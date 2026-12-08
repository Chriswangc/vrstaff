/**
 * ============================================================
 * graph.spec.ts — 知识图谱（浏览器级）
 * ============================================================
 *
 * ⭐ 这条 spec 补的是一个**功能缺口**, 不是补一个断言:
 *   GraphView.tsx 的文件头注释一直写着"侧栏图例可点击 toggle（筛选图谱）",
 *   styles.legend / legendTitle / legendItem 三个样式与 toggleLabel() 也都在,
 *   但 JSX 从未渲染过 —— toggleLabel 是死代码(git 913d8fe 引入后一次没被调用),
 *   用户按文档预期找不到图例, 也无法按节点类型过滤。
 *   本轮把图例接上(并把标签集改成**数据驱动**), 这里用浏览器级用例钉住行为。
 *
 * ⚠️ 前置条件: 图谱必须有节点, 否则图例无从谈起。
 *   E2E 后端用**隔离的 SQLite**, 里面默认没有任何文档 → 管理员的
 *   permitted_doc_ids 为空。
 *   ⭐ 2026-10-20 起, 空 permitted 的语义是"**只隐藏用户文档**, 内置种子图谱
 *   始终可见"(此前是"查询前短路返回空图" —— 那与后端 docstring 承诺的
 *   "内置种子数据始终可见"自相矛盾, 零权限用户的图谱页是彻底空白)。
 *   于是**本文件不再需要上传探针文档**来造前置条件: 共享图谱里的种子节点
 *   (实测 195 个 / 8 种标签) 一直都在。
 *   而"零权限用户不得看到任何 Document 节点"这条安全不变量, 由下面
 *   「零权限用户看到的是种子图谱, 不是空白页」这条用例守住。
 *
 * ⚠️ 为什么断言要精确到"少了几个节点", 而不是"点击后页面没崩":
 *   G6 画在 canvas 上, DOM 里看不到节点 —— "筛选有没有真的生效"只能从
 *   **统计数字**上观察。而数字如果不精确, 这个功能就没被测到:
 *   画布照样在, 工具条照样有数字, 唯独筛掉的节点其实还在。
 *   于是工具条报的是**当前画出来的**数量(见 GraphView 的 filterGraphData),
 *   用例据此做精确差值断言。
 *
 * ⚠️ 标签集合不写死: 用例从**图例本身**收集当前图里的标签类型
 *   (图例就是 UI 自己的分类学), 再用它去过滤后端返回的节点 ——
 *   这样"界面口径"与"断言口径"天然一致, 后端加标签也不用改用例。
 *   这条同时守住"标签集数据驱动": 写死 9 种标签的话, 图谱里 "Tool" 这类
 *   别处写进来的标签(实测共享图谱有 8 个)就永远画不出来, 而接口的
 *   node_count 仍把它们算进去 → 工具条数字与画面对不上。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 240_000 })

interface GraphNode {
  id: string
  name?: string
  label: string
}
interface GraphData {
  nodes: GraphNode[]
  edges: { source: string; target: string; type: string }[]
  stats?: { node_count?: number; edge_count?: number }
}

/** 在页面上下文里带 token 取全图数据。 */
async function fetchGraph(page: Page): Promise<GraphData> {
  return page.evaluate(async () => {
    const token = window.localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/graph', {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    if (!res.ok) throw new Error(`图谱接口失败: ${res.status}`)
    return res.json()
  })
}

/** 进图谱视图并等到画布真的画出来。 */
async function openGraph(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'graph')
  await expect(page.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
  await expect(page.getByTestId('graph-stats')).toBeVisible({ timeout: 60_000 })
}

/** 读工具条上的「N 节点 · M 关系」。 */
async function readStats(page: Page): Promise<{ nodes: number; edges: number }> {
  // ⭐⭐ 8-W: 工具条上的数是**异步到位**的 (图数据回来之后才写进去) ——
  //   读一次就判会拿到空壳 ⇒ 假红。⇒ 用会重试的 poll。
  let nodes = -1
  let edges = -1
  await expect
    .poll(
      async () => {
        const text = await page.getByTestId('graph-stats').innerText()
        const m = text.match(/(\d+)\s*节点\s*·\s*(\d+)\s*关系/)
        nodes = m ? Number(m[1]) : -1
        edges = m ? Number(m[2]) : -1
        return nodes >= 0 && edges >= 0
      },
      { timeout: 30_000, message: '图谱工具条统计一直没出现「N 节点 · M 关系」' },
    )
    .toBe(true)
  return { nodes, edges }
}

/** 从图例收集当前图里的标签类型（图例 = UI 自己的分类学）。 */
async function legendLabels(page: Page): Promise<string[]> {
  return page
    .locator('[data-testid^="graph-legend-"]')
    .evaluateAll((els) =>
      els.map((e) => (e.getAttribute('data-testid') || '').replace('graph-legend-', '')),
    )
}

test.describe('知识图谱（浏览器级）', () => {
  test('零权限用户看到的是种子图谱, 不是空白页', async ({ page }) => {
    /**
     * ⭐ 2026-10-20 新增: E2E 隔离后端里的管理员**没有任何文档权限**
     *   → permitted_doc_ids 为空。
     *
     *   修复前: 后端在查询前短路返回空图 → 图谱页彻底空白(用户看到的是
     *   "这个功能坏了"), 而真实 Neo4j 里有 195 个非 Document 节点躺着。
     *   修复后: 空 permitted 只隐藏**用户文档**, 种子图谱始终可见。
     *
     *   两条断言合起来才是完整契约:
     *     ① 节点数 > 0        → 种子图谱看得见(不再是空白页)
     *     ② Document 节点 = 0 → 用户文档一个都没泄露(安全不变量没松)
     */
    await openGraph(page)
    const data = await fetchGraph(page)

    expect(
      data.nodes.length,
      '零权限用户应看到种子图谱 —— 若为 0, 说明后端又短路成空图了',
    ).toBeGreaterThan(0)

    expect(
      data.nodes.filter((n) => n.label === 'Document').length,
      '零权限用户不得看到任何 Document 节点(用户文档一个都不能泄露)',
    ).toBe(0)
  })

  test('渲染出画布, 且工具条统计与后端口径一致', async ({ page }) => {
    await openGraph(page)

    const data = await fetchGraph(page)
    const labels = new Set(await legendLabels(page))

    // 只统计"图例里有的类型" —— 与前端 filterGraphData 的口径完全一致
    const visible = data.nodes.filter((n) => labels.has(n.label))
    const ids = new Set(visible.map((n) => n.id))
    const visibleEdges = data.edges.filter((e) => ids.has(e.source) && ids.has(e.target))

    const stats = await readStats(page)
    expect(stats.nodes, `工具条节点数与后端口径不一致`).toBe(visible.length)
    expect(stats.edges, `工具条关系数与后端口径不一致`).toBe(visibleEdges.length)
  })

  test('图例列出图里出现的每种节点类型与数量', async ({ page }) => {
    await openGraph(page)
    const data = await fetchGraph(page)
    const labels = await legendLabels(page)

    if (data.nodes.length === 0) {
      // ⚠️⚠️ 2026-12-08 切片 4 · 4-15: 这里原来写的是 `test.skip(true, ...)` ——
      //   那是**恒真** skip ⇒ 与「整条用例被停用」在源码上**不可区分**
      //   ⇒ 「按事实 skip」与「永久停用」没法用结构守卫分开 ⇒
      //   一条永久停用的用例可以藏在"看起来像条件 skip"的外衣下。
      //   ⇒ 改成**条件式** skip（条件由运行期事实决定）⇒ 语义不变，
      //     但源码层面能一眼看出它是「事实驱动的跳过」而不是「被停用的用例」。
      //   (Playwright 的 `test.skip(条件, 理由)` 在用例体内是运行时生效的。)
      test.skip(data.nodes.length === 0, '当前图谱为空(管理员没有任何文档在范围内) → 没有节点类型可列')
    }

    // 图例的标签集合 == 图里出现的标签集合(数据驱动, 不写死)
    const inData = Array.from(new Set(data.nodes.map((n) => n.label))).sort()
    expect([...labels].sort()).toEqual(inData)

    // 图例上标的数量 == 该类型的节点数
    for (const label of labels) {
      const count = data.nodes.filter((n) => n.label === label).length
      await expect(page.getByTestId(`graph-legend-${label}`)).toContainText(String(count), {
        timeout: 15_000,
      })
    }
  })

  test('点击图例能按节点类型筛选, 且统计随之变化', async ({ page }) => {
    await openGraph(page)

    const data = await fetchGraph(page)
    const labels = await legendLabels(page)
    const before = await readStats(page)

    // 挑一个**当前确实有节点**的类型, 否则差值恒为 0, 断言就没有分辨力
    const target = labels.find((l) => data.nodes.filter((n) => n.label === l).length > 0)
    expect(target, `图谱里一个节点类型都没有, 无法验证筛选`).toBeTruthy()

    const removed = data.nodes.filter((n) => n.label === target).length
    const item = page.getByTestId(`graph-legend-${target}`)

    // 默认是"开"的
    await expect(item).toHaveAttribute('aria-pressed', 'true')

    await item.click()

    // 关掉之后: 状态变了, 且统计精确地少了这一类的节点数
    await expect(item).toHaveAttribute('aria-pressed', 'false')
    const after = await readStats(page)
    expect(after.nodes, `关掉「${target}」后节点数应减少 ${removed}`).toBe(before.nodes - removed)

    // 再点回来 → 数字还原(筛选是可逆的, 不是只能关不能开)
    await item.click()
    await expect(item).toHaveAttribute('aria-pressed', 'true')
    await expect
      .poll(async () => (await readStats(page)).nodes, { timeout: 30_000 })
      .toBe(before.nodes)
  })

  test('刷新不会偷偷把用户的筛选重置掉', async ({ page }) => {
    await openGraph(page)

    const labels = await legendLabels(page)
    const target = labels[0]
    const item = page.getByTestId(`graph-legend-${target}`)

    await item.click()
    await expect(item).toHaveAttribute('aria-pressed', 'false')
    const filtered = await readStats(page)

    // 双汉字按钮("刷 新")的可访问名带空格 → 用容忍空白的正则
    await page.getByRole('button', { name: /刷\s*新/ }).click()

    // 刷新后筛选仍在(否则用户刚筛好的视图被一次刷新抹掉, 且毫无提示)
    await expect(item).toHaveAttribute('aria-pressed', 'false')
    await expect
      .poll(async () => (await readStats(page)).nodes, { timeout: 60_000 })
      .toBe(filtered.nodes)
  })

  test('图谱加载过程中不产生失败请求 / 未捕获异常', async ({ page }) => {
    const badResponses: string[] = []
    const pageErrors: string[] = []
    page.on('pageerror', (e) => pageErrors.push(String(e)))
    page.on('response', (res) => {
      if (res.status() >= 400 && !res.url().includes('favicon')) {
        badResponses.push(`${res.status()} ${res.url()}`)
      }
    })

    await openGraph(page)

    expect(pageErrors, `页面出现未捕获异常:\n${pageErrors.join('\n')}`).toEqual([])
    expect(badResponses, `出现失败请求:\n${badResponses.join('\n')}`).toEqual([])
  })
})
