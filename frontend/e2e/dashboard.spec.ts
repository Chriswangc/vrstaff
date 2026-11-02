/**
 * ============================================================
 * dashboard.spec.ts — 概览大盘（浏览器级）
 * ============================================================
 *
 * ⭐ 这条 spec 的存在理由: 2026-10-19 修过一个"概览页永远停在骨架屏"的
 *   故障(下游 Neo4j 连得上但不返回 → 降级分支成死代码 → 页面卡在加载态)。
 *   修完之后的断言是 `locator('.ant-statistic, .ant-skeleton, .ant-empty')` ——
 *   **骨架屏也算通过**。于是"加载中"和"加载完成"在断言里是同一件事,
 *   真挂死反而测不出来: 页面看起来跟修之前一模一样, 用例却是绿的。
 *
 *   这里改成三件事分开断言:
 *     1. 必须**离开**加载态(骨架屏消失, 标题出现)
 *     2. KPI 的数字必须与后端接口返回的**一致**(不是"有数字就行")
 *     3. 刷新之后仍然能加载出来(不是只在首屏能加载)
 *
 * ⚠️ 为什么不用 vitest / backend/tests_e2e 覆盖这件事:
 *   前者不渲染, 后者不过浏览器 —— "骨架屏有没有被替换成真数据"这件事,
 *   只有真浏览器看得见。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

/** 大盘接口在本机可能偏慢(要聚合 Neo4j + Milvus + SQLite), 预算给足。 */
test.describe.configure({ timeout: 180_000 })

interface DashboardStats {
  kpi: {
    doc_count: number
    chunk_count: number
    node_count: number
    relation_count: number
    conversation_count: number
    question_count: number
  }
}

/**
 * 在**页面上下文里**带 token 调后端接口。
 *
 * ⚠️ 为什么不用 `page.request.get(...)`: 应用把 token 放在 localStorage,
 *   由 api/client.ts 手工拼 Authorization 头 —— `page.request` 不带这个头,
 *   直接调会 401, 于是"接口返回了 401"被误读成"接口返回了数据"。
 *   在页面里 fetch 才能复用同一份 token 与同一套头。
 */
async function fetchStats(page: Page): Promise<DashboardStats> {
  return page.evaluate(async () => {
    const token = window.localStorage.getItem('vrstaff_access_token')
    const res = await fetch('/api/dashboard/stats', {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    if (!res.ok) throw new Error(`大盘接口失败: ${res.status}`)
    return res.json()
  })
}

/** 进概览视图。 */
async function openDashboard(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'dashboard')
}

/** 取一张 KPI 卡的数字（取卡片文本里的第一个数字）。 */
async function kpiNumber(page: Page, title: string): Promise<number> {
  const card = page.locator('.ant-statistic').filter({ hasText: title })
  await expect(card, `KPI「${title}」没渲染出来`).toBeVisible({ timeout: 30_000 })
  // ⭐⭐ 8-W: KPI 上的数是**异步到位**的 (大盘接口回来之后才写进去) ——
  //   读一次就判会拿到占位值 ⇒ 假红。⇒ 用会重试的 poll。
  let value = -1
  await expect
    .poll(
      async () => {
        const text = await card.innerText()
        const m = text.match(/\d+/)
        value = m ? Number(m[0]) : -1
        return value
      },
      { timeout: 30_000, message: `KPI「${title}」里一直没有数字` },
    )
    .toBeGreaterThanOrEqual(0)
  return value
}

test.describe('概览大盘（浏览器级）', () => {
  test('最终加载出真实 KPI, 而不是永远停在骨架屏', async ({ page }) => {
    await openDashboard(page)

    // 加载完成 → 标题出现(加载态只有骨架屏, 没有这个标题)
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })

    // ⭐ 骨架屏必须**消失**。只断言"有 statistic 或 skeleton"是不够的 ——
    //   那等于把"还没加载完"当成"加载好了"。
    await expect(page.locator('.ant-skeleton')).toHaveCount(0, { timeout: 30_000 })

    // 四张 KPI 卡的标题都在(照抄 DashboardView.tsx 的文案)
    for (const title of ['文档总数', '知识分片', '图谱节点', '会话']) {
      await expect(page.locator('.ant-statistic').filter({ hasText: title })).toBeVisible({
        timeout: 30_000,
      })
    }
  })

  test('KPI 数字与后端接口返回一致', async ({ page }) => {
    await openDashboard(page)
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })

    const stats = await fetchStats(page)

    expect(await kpiNumber(page, '文档总数')).toBe(stats.kpi.doc_count)
    expect(await kpiNumber(page, '知识分片')).toBe(stats.kpi.chunk_count)
    expect(await kpiNumber(page, '图谱节点')).toBe(stats.kpi.node_count)
    expect(await kpiNumber(page, '会话')).toBe(stats.kpi.conversation_count)
  })

  test('图谱节点数是真值, 不是被静默降级掉的 0', async ({ page }) => {
    await openDashboard(page)
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })

    const stats = await fetchStats(page)

    // ⚠️ 本文件原有的"KPI 数字与后端接口返回一致"是**一致性**断言 ——
    //   界面与接口**一起**说 0 时它照样绿(曾就是这样: 大盘把 sqlite3 的
    //   `.fetchall()` 用在了 neo4j 的 `Result` 上 → AttributeError →
    //   整块图谱统计降级成 0 → 界面与接口一致地显示"空图谱")。
    //   这里直接问**真值**: 本机 Neo4j 是 seed 过的, 节点数必须 > 0。
    //
    // ⚠️ 为什么不用 /api/graph 做交叉核对: E2E 隔离后端里的 admin 没有任何
    //   文档权限 → permitted_doc_ids 为空 → 图谱接口在查询前就短路返回空图,
    //   它恒为 0, 拿它当基准会得到一条**永远不会红**的断言。
    //   (这个事实本身是"空 permitted 是否仍显示种子图谱"那条待决策的直接证据。)
    expect(
      stats.kpi.node_count,
      '大盘的图谱节点数是 0 —— Neo4j 统计被静默降级了(曾把 sqlite3 的 ' +
        '.fetchall() 用在 neo4j 的 Result 上)。若本机 Neo4j 确实没数据, ' +
        '请先 ./start.sh seed',
    ).toBeGreaterThan(0)
  })

  test('刷新数据后仍然加载得出 KPI（不会卡回骨架屏）', async ({ page }) => {
    await openDashboard(page)
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })

    // ⚠️ 四字中文按钮: antd 对**双汉字**按钮会在可访问名里插空格("删 除"),
    //   四字按钮是否插空格随版本而变 —— 一律用容忍空白的正则, 别写字面量。
    await page.getByRole('button', { name: /刷\s*新\s*数\s*据/ }).click()

    // 刷新期间会短暂回到加载态, 结束后必须重新出现真实内容
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })
    await expect(page.locator('.ant-skeleton')).toHaveCount(0, { timeout: 30_000 })
  })

  test('加载过程中不产生失败请求 / 未捕获异常', async ({ page }) => {
    const badResponses: string[] = []
    const pageErrors: string[] = []
    page.on('pageerror', (e) => pageErrors.push(String(e)))
    page.on('response', (res) => {
      if (res.status() >= 400 && !res.url().includes('favicon')) {
        badResponses.push(`${res.status()} ${res.url()}`)
      }
    })

    await openDashboard(page)
    await expect(page.getByRole('heading', { name: '知识库总览' })).toBeVisible({ timeout: 90_000 })

    expect(pageErrors, `页面出现未捕获异常:\n${pageErrors.join('\n')}`).toEqual([])
    expect(badResponses, `出现失败请求:\n${badResponses.join('\n')}`).toEqual([])
  })
})
