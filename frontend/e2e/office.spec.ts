/**
 * ============================================================
 * office.spec.ts — 虚拟办公室场景（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   办公室是 2026-10-22 新增的"全局态势页", 2026-10-23 又做了场景化改造。
 *   它的**语义契约**(四态 → 场景载体 / 失败 ≠ 全员空闲 / 工位=固定座位)
 *   目前只由 vitest 的 officeScene.test.tsx 在**组件层**守着 —— 而组件层
 *   用 mock 数据, 验不到"后端真的下了什么状态"。
 *
 *   这一层只有真浏览器 + 真后端能验:
 *     · /api/office 的返回有没有真的落到工位上
 *     · 抽屉里的详情是不是来自 /api/office/{id}
 *     · 场景里那 9 个位置是不是真的按 API 顺序落座
 *     · 主管位点进去是不是真的进主管首页
 *
 * ⚠️ 不做的一件事:
 *   **不**断言"某个人此刻是执行中" —— 那是时序事实, 会 flaky。
 *   只断言"状态来自后端, 且四态映射到正确的场景载体"。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 120_000 })

/** 进入办公室场景视图并等场景渲染出来。 */
async function openOffice(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'office')
  await expect(page.getByTestId('office-page')).toBeVisible({ timeout: 30_000 })
}

test.describe('虚拟办公室（浏览器级）', () => {
  test('场景渲染出工位阵, 且工位数与后端在册人数一致', async ({ page }) => {
    await openOffice(page)

    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first()).toBeVisible({ timeout: 30_000 })

    // 工位数 = 后端 /api/office 下发的员工数(通过 HUD 的人数交叉核对)
    const hud = page.getByTestId('office-hud')
    await expect(hud).toBeVisible({ timeout: 10_000 })
    // ⭐⭐ 8-W: HUD 上的在册人数是**异步到位**的 (概览接口回来之后才写进去) ——
    //   读一次就判会拿到还没填的壳 ⇒ 假红。⇒ 用会重试的 poll。
    let headcount = -1
    await expect
      .poll(
        async () => {
          const t = (await hud.innerText()) || ''
          const m = t.match(/(\d+)\s*位员工在册/)
          headcount = m ? Number(m[1]) : -1
          return headcount
        },
        { timeout: 20_000, message: '公告板一直没给出在册人数' },
      )
      .toBeGreaterThanOrEqual(0)

    expect(
      await desks.count(),
      `工位数(${await desks.count()})与公告板在册人数(${headcount})对不上`,
    ).toBe(headcount)
  })

  test('⭐ 工位顺序 = 后端顺序(工位是固定座位, 前端不重排)', async ({ page }) => {
    await openOffice(page)
    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first()).toBeVisible({ timeout: 30_000 })

    // 从 API 拿权威顺序
    const apiOrder = await page.evaluate(async () => {
      const token = localStorage.getItem('vrstaff_access_token')
      const resp = await fetch('/api/office', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!resp.ok) return null
      const body = await resp.json()
      return (body.employees ?? []).map((e: { employee_id: string }) => e.employee_id)
    })
    expect(apiOrder, '拿不到 /api/office 的员工顺序').toBeTruthy()

    // DOM 顺序 = 视觉顺序 = 名单顺序
    const domOrder = await desks.evaluateAll((els) =>
      els.map((el) => (el.getAttribute('data-testid') ?? '').replace('office-desk-', '')),
    )
    expect(domOrder, '工位 DOM 顺序与后端顺序不一致').toEqual(apiOrder!)
  })

  test('⭐ 每个工位的状态文字都在后端给的四态取值里', async ({ page }) => {
    await openOffice(page)
    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first()).toBeVisible({ timeout: 30_000 })

    // 取后端下发的状态集合
    const backendStates = await page.evaluate(async () => {
      const token = localStorage.getItem('vrstaff_access_token')
      const resp = await fetch('/api/office', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!resp.ok) return null
      const body = await resp.json()
      return (body.employees ?? []).map((e: { work_state: string }) => e.work_state)
    })
    expect(backendStates, '拿不到 /api/office 的状态').toBeTruthy()

    // 页面上的 data-work-state 必须与后端一致(前端不许自己改状态)
    const domStates = await desks.evaluateAll((els) =>
      els.map((el) => el.getAttribute('data-work-state')),
    )
    expect(domStates).toEqual(backendStates!)

    // ⭐ 且取值必须落在合法集合里 —— 出现第五种取值就是契约破了
    const LEGAL = ['running', 'awaiting_approval', 'queued', 'idle', 'unknown']
    for (const s of domStates) {
      expect(LEGAL, `工位状态出现非法取值: ${s}`).toContain(s)
    }
  })

  test('⭐ 「未知」绝不能被画成「空闲」', async ({ page }) => {
    await openOffice(page)
    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first()).toBeVisible({ timeout: 30_000 })

    // 逐个工位: unknown 态的可见文字必须是"状态未知", 且不挂"空闲"的物件
    for (const state of await desks.evaluateAll((els) =>
      els.map((el) => el.getAttribute('data-work-state')),
    )) {
      if (state !== 'unknown') continue
      const idx = (await desks.evaluateAll((els) =>
        els.map((el) => el.getAttribute('data-work-state')),
      )).indexOf(state)
      const desk = desks.nth(idx)
      // ⭐⭐ 8-W: 工位上的文字是**异步到位**的 (办公室概览回来之后才渲染) ——
      //   读一次就判会拿到还没填状态的空壳 ⇒ 假红。⇒ 用会重试的断言。
      await expect(desk, '未知态的工位没渲染出来').toBeVisible({ timeout: 20_000 })
      await expect(desk, '未知态的工位没有说明"状态未知"').toContainText('状态未知', {
        timeout: 20_000,
      })
      await expect(desk, '未知态的工位上出现了"空闲"字样').not.toContainText('空闲', {
        timeout: 20_000,
      })
      break
    }
  })

  test('⭐ 降级时必须有横幅 —— "算不出来"不能显示成"全员空闲"', async ({ page }) => {
    await openOffice(page)
    await expect(page.getByTestId('office-page')).toBeVisible({ timeout: 30_000 })

    // 后端没报降级时**不该**有横幅; 报降级时必须有。
    // 这里断言的是"横幅与后端 degraded 字段一致", 而不是"横幅永远存在"。
    const backendDegraded = await page.evaluate(async () => {
      const token = localStorage.getItem('vrstaff_access_token')
      const resp = await fetch('/api/office', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!resp.ok) return null
      const body = await resp.json()
      return !!body.degraded
    })
    expect(backendDegraded, '拿不到 /api/office 的 degraded 字段').not.toBeNull()

    const banner = page.getByTestId('office-degraded')
    if (backendDegraded) {
      await expect(banner).toBeVisible({ timeout: 10_000 })
      await expect(banner).toContainText('状态未知')
    } else {
      await expect(banner).toHaveCount(0)
    }
  })

  test('⭐ 点工位 → 抽屉打开, 且内容来自该员工', async ({ page }) => {
    await openOffice(page)
    const desks = page.locator('[data-testid^="office-desk-"]')
    await expect(desks.first()).toBeVisible({ timeout: 30_000 })

    // 取第一个工位的 id 与展示名
    const target = await desks.first().evaluate((el) => ({
      id: (el.getAttribute('data-testid') ?? '').replace('office-desk-', ''),
      name: (el.querySelector('.office-nameplate-name')?.textContent ?? '').trim(),
    }))
    expect(target.id).toBeTruthy()

    await desks.first().click()

    // ⭐ 2026-10-29 双模块 IA: 员工详情由**全局抽屉**承载 (AppDrawer),
    //   testid 是 app-drawer-employee (不再是办公室页面自己的 office-drawer)。
    const drawer = page.getByTestId('app-drawer-employee')
    await expect(drawer).toBeVisible({ timeout: 20_000 })
    // 抽屉里必须有这个人的名字 —— 点谁看谁
    await expect(drawer).toContainText(target.name, { timeout: 10_000 })
  })

  test('⭐ 主管位 → 真的进主管首页, 且不占工位编制', async ({ page }) => {
    await openOffice(page)
    const chief = page.getByTestId('office-chief')
    await expect(chief).toBeVisible({ timeout: 30_000 })

    // 主管是固定实体, **不是**工位 —— 不该带 office-desk 类名
    await expect(chief).not.toHaveClass(/office-desk\b/)

    await chief.click()
    await expect(page.getByTestId('chief-home')).toBeVisible({ timeout: 20_000 })
  })

  test('空工位不可点(空位是编制信息, 不是待激活的按钮)', async ({ page }) => {
    await openOffice(page)
    const empty = page.locator('[data-testid^="office-empty-desk-"]')
    const emptyCount = await empty.count()

    // 9 个位置: 有人坐的 + 空着的 = 9
    const occupied = await page.locator('[data-testid^="office-desk-"]').count()
    expect(occupied + emptyCount, '工位编制总数不是 9').toBe(9)

    if (emptyCount > 0) {
      await expect(empty.first()).not.toHaveAttribute('role', 'button')
      await expect(empty.first()).not.toHaveAttribute('tabindex', '0')
    }
  })

  test('⭐ 沉浸模式: 藏起外壳(全局顶栏 + 工位栏), ESC 退出', async ({ page }) => {
    await openOffice(page)
    const toggle = page.getByTestId('office-immersive-toggle')
    await expect(toggle).toBeVisible({ timeout: 30_000 })

    await toggle.click()

    // ⭐⭐ 沉浸态要藏的是**外壳的两根栏**:
    //   全局顶栏 (TopNav, 品牌 + 用户菜单) 与**应用左栏** (ModuleRail)。
    //   ⚠️ 这里曾经断言 `.shell-sider` —— 那是**旧 LeftNav** 的类, 文件早删了,
    //   于是这条断言恒真, 沉浸态其实**一根栏都没藏**(2026-10-29 浏览器级实测:
    //   body 上有 office-immersive 类, 但 .topnav 与 .station-rail 仍 display:block)。
    //   ⇒ 断言必须跟着组件的**当前**类名走, 且断言"**看不见**"而不是"不存在"。
    await expect(page.getByTestId('topnav')).toBeHidden({ timeout: 10_000 })
    await expect(page.getByTestId('module-rail')).toBeHidden()

    // ESC 退出沉浸 —— 必须能回到正常界面, 否则用户被困住
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('topnav')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('module-rail')).toBeVisible()
  })

  test('⭐ 名册只请求一次(并发去重): 办公室与工位栏不各自打一遍 /api/employees', async ({ page }) => {
    const employeesCalls: string[] = []
    page.on('request', (req) => {
      const url = req.url()
      if (url.includes('/api/employees')) employeesCalls.push(url)
    })

    await openOffice(page)
    await expect(page.getByTestId('office-page')).toBeVisible({ timeout: 30_000 })
    await page.waitForTimeout(2_000)

    // ⭐ 名册请求的触发点已收敛到**一个**: 应用左栏 ModuleRail 的 30s 轮询。
    //   (2026-10-29 双模块 IA 之前是四处: 工位栏 / 总览页 / 主管首页 / 工作台,
    //    它们的守卫都是 `employees.length === 0` ⇒ 首屏并发打出一样的请求。)
    //   store 侧另有"同一时刻只允许一次在飞"的去重, 那是**请求去重**,
    //   不是**触发点去重** —— 本条守的是后者: 触发点别又长回去。
    //
    //   ⚠️ 为什么不能"有数据就不请求": 左栏的 30s 轮询是为了**刷新**状态灯,
    //   跳过就等于状态永远停在首屏那一帧。⇒ 只合并并发, 不合并顺序请求。
    expect(
      employeesCalls.length,
      `名册请求打了 ${employeesCalls.length} 次(应恰好 1 次): ${employeesCalls.join(', ')}`,
    ).toBe(1)
  })
})

// ============================================================
// 编排页（页签）
// ============================================================

test.describe('任务编排页（浏览器级）', () => {
  test('DAG 画布渲染出节点与图例, 且节点类型七类齐全', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'orchestration')

    await expect(page.getByTestId('dag-canvas')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('dag-legend')).toBeVisible()

    // ⭐ 七类节点着色契约(entry/planner/agent/employee/hitl/gate/fusion)
    for (const type of ['entry', 'planner', 'agent', 'employee', 'hitl', 'gate', 'fusion']) {
      await expect(page.getByTestId(`dag-legend-${type}`)).toBeVisible({ timeout: 10_000 })
    }

    // 节点真的渲染出来了(不是只有图例)
    const nodes = page.locator('[data-testid^="dag-node-"]')
    expect(await nodes.count(), 'DAG 画布一个节点都没渲染').toBeGreaterThan(0)
  })

  // ⭐⭐ 审计流水页签的契约已迁到 actionBusAudit.spec.ts (2026-10-31 批次 8-Q)。
  //   原来这里只有一条 `emptyHint.or(table).first()` 的**二选一**断言 ——
  //   空态出现时通过、表格出现时**也**通过 ⇒ 检出能力为零, 而且它只说
  //   "有东西出现了", 根本没说那东西**对不对**(列齐不齐 / 口径一不一 /
  //   幂等键摊没摊开 / 高风险行高不高亮 / 审批入口点不点得动)。
  //   ⇒ 新文件用**路由拦截**把两种形态都做成确定的, 并把上面这些一并钉住。
  //   规则只写一处: 这个页签的契约只归 actionBusAudit.spec.ts 管。

  test('任务台页签可从编排页直达(页签归位后仍能到)', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'orchestration')
    await page.getByText('任务台', { exact: true }).click()
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
  })
})
