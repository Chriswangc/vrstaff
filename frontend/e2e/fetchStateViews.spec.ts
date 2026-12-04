/**
 * ============================================================
 * fetchStateViews.spec.ts — 六个视图的「取不到」覆盖 + 计数的三态 (浏览器级)
 * ============================================================
 *
 * ⭐⭐⭐ 本文件补的是 **8-AA 报告 §7 登记的欠账**:
 *   「其余 6 视图的浏览器级『取不到』覆盖仍为零」——
 *   workspace / docs / graph / dashboard / orchestration / tasks
 *   ⇒ 上一批只钉住了 chat / employees / extensions / admin / observability。
 *
 * ⭐⭐⭐ 同时它是 **8-AB 两个实测缺陷**的浏览器级证据:
 *   ① AB1 员工工作台页签「任务 (0)」与**同一块面板**的正文「取不到这份数据」打架
 *   ② AB2 任务台页签: **加载中**显示 store 初始值 0 ⇒ "还没取过"被渲染成"真的是 0";
 *      **取不到**显示 '—' ⇒ 而 '—' 是"还没取到"的语言 ⇒ 两个状态被压成一个
 *
 * ⭐⭐⭐ 三态各是什么 (规则只写一处: fetchState.ts 的 countLabel()):
 *   · error    ⇒ '?'  —— 取到了但取挂了
 *   · loading  ⇒ '—'  —— 还在取(还没有数)
 *   · 真值     ⇒ N   —— 真的是这个数(**0 也是真话**)
 *
 * ⭐⭐⭐⭐ 断言纪律 (每一条都是踩过的坑):
 *   · 断言**限定在画布** (.view-enter) 或**指定抽屉** (app-drawer-*) ——
 *     抽屉型视图是 portal, 画布断言对它无效; 左栏又永远在外头。
 *   · 否定断言**收窄到被测对象**: 「任务 (0)」这种 pattern 在工作台里唯一,
 *     不写死整页 (整页里别的组件也会说「任务」)。
 *   · `getByRole('tab', {name})` 默认是**子串**匹配 ⇒ 「任务」会连「任务台」一起匹上
 *     ⇒ 用正则加括号锚死, 或显式 exact。
 *   · **正对照必须有**: 「真的是 0 时就该显示 0」那条不许省 ——
 *     否则「把 0 也抹成问号」的改动能让所有否定断言全绿。
 *   · 拦截路由**只按 pathname 判** (glob 会误伤 vite 的源码模块)。
 *   · 「还在取」这个状态**不能**靠失败接口造 ⇒ 只能靠**挂住**请求(永不响应)。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView, gotoModule } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 120_000 })

/** 让 admin 的页面挂上应用外壳。 */
async function openApp(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
}

/**
 * ⭐ 让某个 API 端点**失败** (只按 pathname 判 —— glob 会误伤 vite 源码模块)。
 *
 * ⚠️ **返回被拦截的请求清单** —— 为什么要有它:
 *   「断言失败了」有两种可能: ① 产品的失败态没渲染出来; ② **拦截根本没命中**
 *   (端点路径写错 / 那个视图压根没发这个请求)。
 *   ⇒ 不把「命中了几次」记下来, 这两种情况的失败信息**一模一样** ⇒ 只能靠猜。
 *   ⇒ 每条用例先断言 `hits.length > 0` ⇒ 两种情况立刻分开。
 */
async function failApi(page: Page, pathname: string, status = 500): Promise<string[]> {
  const hits: string[] = []
  await page.route(
    (url) => url.pathname === pathname,
    async (route) => {
      // ⚠️ handler 里拿不到匹配函数的 `url` 参数 (那是另一个闭包) ——
      //   用 route.request().url() 自己取 pathname。
      hits.push(new URL(route.request().url()).pathname)
      await route.fulfill({
        status,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'E2E 注入的故障' }),
      })
    },
  )
  return hits
}

/** 让某个 API 端点返回一个**自定义载荷** (200)。 */
async function fulfillApi(page: Page, pathname: string, body: unknown): Promise<void> {
  await page.route(
    (url) => url.pathname === pathname,
    async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(body),
      })
    },
  )
}

/**
 * ⭐ 让某个端点**永不响应** —— 用来构造「还在取」这个状态。
 *
 * ⚠️ 为什么必须有它: 「还在取」与「取不到」是**两个不同的状态**,
 *   而「取不到」只能用失败接口造 ⇒ 加载中只能靠"请求不回来"。
 *   ⇒ 造不出来的那条断言就不该写 (写不出 ⇒ 这条性质测不了 ⇒ 如实登记)。
 */
async function hangApi(page: Page, pathname: string): Promise<void> {
  await page.route(
    (url) => url.pathname === pathname,
    async () => {
      // ⭐ 永不 resolve —— 请求一直在飞 ⇒ 前端的 loading 标志一直为真。
      await new Promise<void>(() => {})
    },
  )
}

/** 画布 (antd Content 上的 .view-enter) —— 左栏在它**外面**。 */
function canvas(page: Page) {
  return page.locator('.view-enter')
}

test.describe('⭐⭐⭐ 计数的三态: 取不到 / 还没取过 / 真值必须可区分', () => {
  test('⭐⭐⭐ 员工工作台 · 任务端点 500 ⇒ 页签「任务 (?)」, 不是「任务 (0)」', async ({
    page,
    request,
  }) => {
    // ⭐⭐⭐ 缺陷 AB1 (探针取证): store 失败时把 total **清零**却仍记着 scope
    //   ⇒ 旧写法 `myTaskTotal ?? '—'` 显示「任务 (0)」,
    //   而**同一块面板**的正文正在说「取不到这份数据」
    //   ⇒ 同一屏两句话互相打架 ⇒ 用户读成"这个员工没有任务" ⇒ 于是**再派一单**。
    const data = await apiGet<{ employees: { employee_id: string }[] }>(request, '/api/employees')
    const emp = (data.employees ?? [])[0]
    expect(emp, '名册是空的 —— 没有可测的员工').toBeTruthy()

    const hits = await failApi(page, '/api/tasks')
    await openApp(page)
    await gotoModule(page, 'workforce')
    const railItem = page.getByTestId(`rail-employee-${emp!.employee_id}`)
    await expect(railItem, '左栏没出现这个员工 —— 名册可能还没加载').toBeVisible({ timeout: 30_000 })
    await railItem.click()

    // ⭐⭐⭐ 前置: 拦截必须**命中** ——
    //   否则「失败态没渲染出来」与「这个视图压根没发这个请求」两种失败
    //   长得一模一样 (都是"找不到那个元素") ⇒ 只能靠猜。
    await expect
      .poll(() => hits.length, {
        timeout: 30_000,
        message: '员工工作台压根没发 /api/tasks ⇒ 拦截没命中, 或工作台没挂载',
      })
      .toBeGreaterThan(0)

    // ⭐ 关键格: 页签上的计数必须**说出"取不到"**, 而不是"0"。
    const tab = page.getByRole('tab', { name: /任务 \(\?\)/ })
    await expect(
      tab,
      '任务端点取不到, 页签却显示「任务 (0)」⇒ 与「这个员工没有任务」完全一样 ⇒ 用户会再派一单',
    ).toBeVisible({ timeout: 30_000 })

    // ⭐⭐ 同屏自相矛盾的另一半: 绝不能同时写「任务 (0)」。
    await expect(
      page.getByRole('tab', { name: /任务 \(0\)/ }),
      '任务端点取不到时页签写了「任务 (0)」⇒ 故障被读成了"没有任务"',
    ).toHaveCount(0)

    // ⭐⭐⭐ 而且必须**进到「任务」页签**才看得到那个失败提示 ——
    //   失败提示在**任务页签的 children** 里, 而工作台默认激活的是「对话」
    //   ⇒ antd Tabs 只渲染**激活**页签的 children ⇒ 不点进去就看不到。
    //   ⇒ 这是 §176「组件层可达 ≠ 产品层可达」的同款: 先问"从哪个入口能走到"。
    const taskTab = page.getByRole('tab', { name: /任务 \(\?\)/ })
    await expect(
      taskTab,
      '任务端点取不到, 页签却显示「任务 (0)」⇒ 与「这个员工没有任务」完全一样 ⇒ 用户会再派一单',
    ).toBeVisible({ timeout: 30_000 })
    await taskTab.click()

    // ⭐⭐⭐ 而且**正文必须说取不到** —— 两句话要一致(这才是修好之后的形态)。
    await expect(
      canvas(page).getByTestId('fetch-notice'),
      '任务端点取不到, 工作台正文没有失败提示 ⇒ 失败被藏起来了',
    ).toBeVisible({ timeout: 30_000 })
  })

  test('⭐⭐⭐ 编排页 · 任务端点**一直挂着** ⇒ 任务台页签「任务台 (—)」, 不是「任务台 (0)」', async ({
    page,
  }) => {
    // ⭐⭐⭐ 缺陷 AB2 的另一半: 旧写法 `taskPhase === 'error' ? '—' : store.tasksTotal`
    //   在**加载中**走 else 分支 ⇒ 显示 store 的初始值 **0**
    //   ⇒ "还没取过"被渲染成"真的是 0"。
    // ⭐ 这里**不能**用失败接口 —— 失败时编排页整页短路成错误态(那是另一条性质),
    //   「还在取」只能靠**挂住**请求来造。
    // ⭐⭐⭐ 而且必须**进到「任务台」深链**才看得到那个页签标签 ——
    //   编排页用的是 **Segmented**(role=radio), 而「任务台 (—)」这个标签住在
    //   **WorkforceView 内部**(role=tab); WorkforceView 是编排页「任务台」页签的
    //   children ⇒ Segmented 没切过去时, **WorkforceView 压根没挂载** ⇒ 那个标签不存在。
    //   ⇒ 这正是 §176「组件层可达 ≠ 产品层可达」的同款: 先问"从哪个入口能走到"。
    await hangApi(page, '/api/tasks')
    await openApp(page)
    await gotoView(page, 'tasks')

    const tab = page.getByRole('tab', { name: /任务台 \(—\)/ })
    await expect(
      tab,
      '任务还在取, 页签却显示「任务台 (0)」⇒ "还没取过"被渲染成了"真的是 0"',
    ).toBeVisible({ timeout: 30_000 })
    await expect(
      page.getByRole('tab', { name: /任务台 \(0\)/ }),
      '任务还在取时页签写了「任务台 (0)」⇒ "还没取过"被渲染成了"真的是 0"',
    ).toHaveCount(0)
  })

  test('⭐⭐⭐ 编排页「任务台」页签 · 任务端点 500 ⇒ 挂问号徽标「任务台 (?)」', async ({ page }) => {
    // ⭐⭐⭐ 8-AC 探针取证 —— 8-AB 报告 §7 曾把「任务台 (?)」在编排页登记成「不可见」
    //   (理由是"编排页失败时整页短路") ⇒ **那条登记是错的**:
    //   整页短路只发生在 **「ActionBus 审计流水」页签**(ActionBusAuditPanel);
    //   而「任务台」页签里的 WorkforceView **保留自己的页签栏** ⇒ 徽标照样看得见
    //   (探针实测: 编排页任务台页签标签 = "任务台 (?)")。
    //   ⇒ 处置: **纠正那条登记** + 把这条性质**固化成守卫**(别让它以后退化)。
    const hits = await failApi(page, '/api/tasks')
    await openApp(page)
    await gotoView(page, 'tasks')

    // ⭐⭐⭐ 前置: 拦截必须**命中** —— 否则分不清"失败态没渲染"与"压根没发请求"。
    await expect
      .poll(() => hits.length, {
        timeout: 30_000,
        message: '编排页压根没发 /api/tasks ⇒ 拦截没命中, 或任务台页签没切过去',
      })
      .toBeGreaterThan(0)

    const tab = page.getByRole('tab', { name: /任务台 \(\?\)/ })
    await expect(
      tab,
      '任务端点取不到, 编排页的任务台页签却显示「任务台 (0)」⇒ 与「真的是没有任务」完全一样',
    ).toBeVisible({ timeout: 30_000 })
    await expect(
      page.getByRole('tab', { name: /任务台 \(0\)/ }),
      '任务端点取不到时编排页写了「任务台 (0)」⇒ 故障被读成了"没有任务"',
    ).toHaveCount(0)
  })

  test('⭐⭐⭐ 审批中心 · 任务端点 500 ⇒ 任务台页签「任务台 (?)」, 不是「任务台 (0)」', async ({
    page,
  }) => {
    // ⭐⭐⭐ 审批中心画布**就是** WorkforceView (App.tsx: `<WorkforceView initialTab="approvals" />`)
    //   ⇒ 它的「任务台」页签标签是渲染出来的 ⇒ 「取不到」在这里看得见。
    // ⚠️ 编排页做不到这件事: 那里失败时**整页**短路成错误态(8-T 的既有设计)。
    await failApi(page, '/api/tasks')
    await openApp(page)
    await gotoView(page, 'approvals')

    const tab = page.getByRole('tab', { name: /任务台 \(\?\)/ })
    await expect(
      tab,
      '任务端点取不到, 任务台页签却显示「任务台 (0)」⇒ 与「真的是没有任务」完全一样',
    ).toBeVisible({ timeout: 30_000 })
    await expect(
      page.getByRole('tab', { name: /任务台 \(0\)/ }),
      '任务端点取不到时页签写了「任务台 (0)」⇒ 故障被读成了"没有任务"',
    ).toHaveCount(0)
  })

  test('⭐⭐ 审批中心 · 任务端点真的返回 0 ⇒ 页签「任务台 (0)」 (正对照)', async ({ page }) => {
    // ⭐ 正对照必须有: 否则「把计数一律写成问号」的改动能让上面三条全绿。
    // ⭐ 用 fulfill(200) 而不是不拦截 ⇒ 这是**真的取到了 0**, 不是"还没取到"。
    await fulfillApi(page, '/api/tasks', { tasks: [], total: 0, active_total: 0 })
    await openApp(page)
    await gotoView(page, 'approvals')

    const tab = page.getByRole('tab', { name: /任务台 \(0\)/ })
    await expect(
      tab,
      '任务端点真的返回了 0, 页签却没写「任务台 (0)」⇒ "确实没有"被说成了"不知道"',
    ).toBeVisible({ timeout: 30_000 })
    await expect(
      page.getByRole('tab', { name: /任务台 \(\?\)/ }),
      '真的没有任务却挂上了问号 ⇒ "正常"被误读成"不知道"',
    ).toHaveCount(0)
    await expect(
      page.getByRole('tab', { name: /任务台 \(—\)/ }),
      '真的没有任务却显示成占位 ⇒ "确实没有"被说成了"还没取到"',
    ).toHaveCount(0)
  })
})

test.describe('⭐⭐ 六个视图的「取不到」必须说出来 (补 8-AA 登记的欠账)', () => {
  test('⭐⭐⭐ 文档抽屉 · 文档端点 500 ⇒ 说「取不到」, 不说「暂无导入文档」', async ({ page }) => {
    await failApi(page, '/api/documents')
    await openApp(page)
    await gotoView(page, 'docs')

    // ⭐ 抽屉型视图是 **portal** ⇒ 画布断言对它无效 ⇒ 必须按抽屉 testid 限定。
    const drawer = page.getByTestId('app-drawer-document')
    await expect(drawer, '文档抽屉没打开 ⇒ 前置条件不成立').toBeVisible({ timeout: 30_000 })

    const notice = drawer.getByTestId('fetch-notice')
    await expect(
      notice,
      '文档端点取不到, 抽屉里没有失败提示 ⇒ 失败被渲染成了空表',
    ).toBeVisible({ timeout: 30_000 })
    await expect(notice).toHaveAttribute('data-phase', 'error')

    // ⭐⭐ 效果断言: 「暂无导入文档」是一句**关于现实的断言** —— 取不到时它是假的。
    await expect(
      drawer,
      '文档端点取不到时说了「暂无导入文档」⇒ 故障被说成了"没有文档"',
    ).not.toContainText('暂无导入文档', { timeout: 20_000 })
  })

  test('⭐⭐⭐ 图谱抽屉 · 图谱端点 500 ⇒ 抽屉里出现失败说明 (不是静默的 0 节点)', async ({
    page,
  }) => {
    const hits = await failApi(page, '/api/graph')
    await openApp(page)
    await gotoView(page, 'graph')

    const drawer = page.getByTestId('app-drawer-graph')
    await expect(drawer, '图谱抽屉没打开 ⇒ 前置条件不成立').toBeVisible({ timeout: 30_000 })

    // ⭐⭐⭐ 前置: 拦截必须**命中** ——
    //   图谱抽屉的**正常空态**也是 <Empty> ⇒ 「有说明且非空」在两种情况下都成立
    //   ⇒ 不先证明"请求真的挂了", 这条断言就**指不出**是哪一种。
    await expect
      .poll(() => hits.length, {
        timeout: 30_000,
        message: '图谱抽屉压根没发 /api/graph ⇒ 拦截没命中, 或抽屉没挂载',
      })
      .toBeGreaterThan(0)

    // ⭐ 图谱的失败态是 antd <Empty description={error}> (它已在 fetchState 的豁免表里
    //   登记为"失败态本身就是那个 Empty") ⇒ 这里断言"**有**失败说明"而不是某个 testid。
    const descriptions = drawer.locator('.ant-empty-description')
    await expect(
      descriptions.first(),
      '图谱端点取不到, 抽屉里连一句失败说明都没有 ⇒ 失败被藏起来了',
    ).toBeVisible({ timeout: 30_000 })
    const texts = (await descriptions.allTextContents()).map((t) => t.trim())
    expect(
      texts.some((t) => t.length > 0),
      `图谱取不到时的说明全是空的: ${JSON.stringify(texts)}`,
    ).toBeTruthy()
  })

  test('⭐⭐⭐ 概览大盘 · 统计端点 500 ⇒ 整页说取不到, 且给「重试」', async ({ page }) => {
    const hits = await failApi(page, '/api/dashboard/stats')
    await openApp(page)
    await gotoView(page, 'dashboard')

    // ⭐⭐⭐ 前置: 拦截必须**命中** ——
    //   否则「失败态没渲染出来」与「这个视图压根没发这个请求」两种失败
    //   长得一模一样 (都是"找不到那个元素") ⇒ 只能靠猜。
    await expect
      .poll(() => hits.length, {
        timeout: 30_000,
        message: '大盘压根没发 /api/dashboard/stats ⇒ 拦截没命中, 或大盘视图没挂载',
      })
      .toBeGreaterThan(0)

    // ⭐ 大盘的整页失败态是 <Empty description={error}> + 「重试」按钮。
    //   ⚠️⚠️ 按钮名必须用**正则**: antd 会给两个汉字的按钮**插一个空格**
    //   (autoInsertSpace) ⇒ 可访问名是「重 试」而不是「重试」
    //   ⇒ 按 '重试' 精确匹配**永远找不到**(实测现场快照: button "重 试")。
    await expect(
      canvas(page).getByRole('button', { name: /重\s*试/ }),
      '大盘取不到时没有「重试」⇒ 用户没法自救',
    ).toBeVisible({ timeout: 30_000 })
    // ⭐⭐ 而且失败原因必须**说出来**(不是一句空 Empty)
    await expect(
      canvas(page),
      '统计端点取不到, 大盘没显示失败原因 ⇒ 失败被藏起来了',
    ).toContainText('E2E 注入的故障', { timeout: 20_000 })
  })

  test('⭐⭐⭐ 编排页审计流水 · 任务端点 500 ⇒ 整页说「取不到这份数据」', async ({ page }) => {
    const hits = await failApi(page, '/api/tasks')
    await openApp(page)
    await gotoView(page, 'orchestration')

    // ⭐⭐⭐ 关键: 整页短路发生在**「ActionBus 审计流水」页签**里, 不在画布页签 ——
    //   OrchestrationPage.tsx 的 ActionBusAuditPanel: phase==='error' ⇒ 整页 return <FetchNotice>。
    //   而「编排画布」页签挂的是 DagCanvas, 它**不发任务请求**;
    //   任务请求是审计流水面板自己发的 (useEffect → loadTasks())。
    //   ⇒ §176「组件层可达 ≠ 产品层可达」: 先问"这个状态在产品里从哪个入口能走到"。
    await page.getByText('ActionBus 审计流水', { exact: true }).click()

    // ⭐⭐⭐ 前置: 拦截必须**命中** ——
    //   否则「失败态没渲染出来」与「请求压根没发」两种失败长得一模一样。
    await expect
      .poll(() => hits.length, {
        timeout: 30_000,
        message: '审计流水页签没发 /api/tasks ⇒ 拦截没命中, 或页签没切过去',
      })
      .toBeGreaterThan(0)

    const notice = canvas(page).getByTestId('fetch-notice')
    await expect(
      notice,
      '任务端点取不到, 编排页审计流水没有失败提示 ⇒ 失败被渲染成了"还没有任务"',
    ).toBeVisible({ timeout: 30_000 })
    await expect(notice).toHaveAttribute('data-phase', 'error')
    await expect(
      canvas(page),
      '任务端点取不到时说了「还没有任务」⇒ 故障被说成了"系统里一个任务都没有"',
    ).not.toContainText('还没有任务', { timeout: 20_000 })
  })

  test('⭐⭐ 编排页审计流水 · 任务端点取得到 ⇒ 画布里**不**出现「取不到」 (正对照)', async ({ page }) => {
    // ⭐ 正对照: 否则「把所有失败态都改成取不到」的改动也能让上面那条绿。
    // ⭐⭐ 而且必须与上面那条**同一个入口**(审计流水页签) ——
    //   正对照控的是**同一个面**; 控另一个面等于没控。
    await fulfillApi(page, '/api/tasks', { tasks: [], total: 0, active_total: 0 })
    await openApp(page)
    await gotoView(page, 'orchestration')
    await page.getByText('ActionBus 审计流水', { exact: true }).click()

    // ⭐⭐⭐ 先肯定后否定 (8-W): 真的取到了 0 个任务 ⇒ 界面该说「还没有任务」。
    //   直接断言"没有取不到提示"会在请求还没回来时就成立 ⇒ **空跑假绿**。
    await expect(
      canvas(page).getByText(/还没有任务/),
      '任务端点取得到 0 条, 审计流水没说「还没有任务」⇒ 肯定状态没出现, 后面的否定断言会空跑',
    ).toBeVisible({ timeout: 30_000 })

    await expect(
      canvas(page).getByTestId('fetch-notice'),
      '任务端点取得到, 画布上却有「取不到」提示 ⇒ 把成功渲染成了失败',
    ).toHaveCount(0)
  })
})
