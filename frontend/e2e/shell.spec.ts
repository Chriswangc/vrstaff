/**
 * ============================================================
 * shell.spec.ts — 双模块外壳契约（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   2026-10-29 双模块 IA 重塑把外壳换成了 TopNav(细品牌条) + ModuleRail(应用左栏)
 *   + MessageDock(通知 FAB), 六大一级页 / 次级下拉 / 工位栏 / 页头标题条**全部退场**,
 *   详情一律走**右抽屉**。旧用例还在点 `topnav-*` / `station-*` / `overview-*`
 *   这些已删除的 testid ⇒ 用例红, 而产品没坏。
 *
 * ⭐ 新的外壳契约 (本文件逐条钉住):
 *   · 左栏是**唯一**的导航面 —— 顶栏不再承担导航
 *   · 两个模块的分组**整体替换**(知识库=会话/文档, 虚拟员工=工位/编排/审批/观测)
 *   · 两个模块**各记各的画布** —— 来回切不丢位置
 *   · 详情走**右抽屉**, 不跳独立页面
 *   · 通知 FAB 只开抽屉, **不发生画布跳转**
 *   · 演示档控件必须挂 DemoBadge
 *
 * ⭐ 这些全部只有**真浏览器**看得见:
 *   vitest 验的是组件渲染, 而"点下去有没有跨视图跳转"、"抽屉有没有被 fixed
 *   定位挤出屏幕"、"切模块后位置还在不在" —— 都要真布局与真导航。
 *
 * ⚠️ 断言纪律:
 *   · **不**断言具体文案 (产品文案会迭代), 只断言结构与状态契约
 *   · **不**用 .first() 糊选择器 (把"选错元素"变成"偶尔通过")
 *   · 跳转类断言一律用"目标视图的标志性元素"落地, 而不是看 URL
 *     (这是单页应用, URL 不变)
 *   · "看不见" vs "不存在"要分清: 组件被**删掉** ⇒ 断言 toHaveCount(0);
 *     元素只是被 CSS 藏起来 ⇒ 断言 toBeHidden() (它还在 DOM 里)
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoChat, gotoModule, gotoView, openSettings } from './nav'

test.use({ storageState: AUTH_STATE_PATH })

/** 主管首页的标志性元素。 */
const CHIEF_HOME = 'chief-home'

// ============================================================
// 一、应用左栏（ModuleRail）
// ============================================================

test.describe('应用左栏（浏览器级）', () => {
  test('⭐ 模块切换是**水平**排布（竖排 → 横排, 2026-10-29 用户要求）', async ({ page }) => {
    await page.goto('/')
    const knowledge = page.getByTestId('module-switch-knowledge')
    const workforce = page.getByTestId('module-switch-workforce')
    await expect(knowledge).toBeVisible({ timeout: 20_000 })
    await expect(workforce).toBeVisible()

    const [kb, wf] = await Promise.all([knowledge.boundingBox(), workforce.boundingBox()])
    expect(kb, '模块入口应有布局盒').not.toBeNull()
    expect(wf, '模块入口应有布局盒').not.toBeNull()

    // ⭐ 断言的是**几何关系**而不是 class 名:
    //   水平排布 ⇒ 两者垂直中心几乎相同、水平方向分开;
    //   竖排 ⇒ 垂直中心相差一整行高度, 水平方向重合。
    const verticalDelta = Math.abs((kb!.y + kb!.height / 2) - (wf!.y + wf!.height / 2))
    expect(verticalDelta, '两个模块入口应在同一行（垂直中心重合）').toBeLessThan(4)
    expect(Math.abs(kb!.x - wf!.x), '两个模块入口应在水平方向分开').toBeGreaterThan(10)
  })

  test('⭐ 知识库模式左栏 = 会话（对话管理）+ 设置; 无「标准 RAG 知识库」标签; 默认画布仍是知识问答', async ({ page }) => {
    await page.goto('/')
    // 默认主画布仍是知识问答（输入框可见）
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    // 对话管理回到左栏：会话分组内嵌 Sidebar
    const convGroup = page.getByTestId('rail-group-会话')
    const settings = page.getByTestId('rail-settings')
    await expect(convGroup).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible()
    await expect(settings).toBeVisible()

    // 顶部模块切换器: 知识库 / 虚拟员工并列可切换
    await expect(page.getByTestId('module-switch-knowledge')).toBeVisible()
    await expect(page.getByTestId('module-switch-workforce')).toBeVisible()
    // 不再出现「标准 RAG 知识库」导航项/标签，也不再有文档/工位分组
    await expect(page.getByTestId('rail-view-chat')).toHaveCount(0)
    await expect(page.locator('.module-rail')).not.toContainText('标准 RAG 知识库')
    await expect(page.getByTestId('rail-group-文档')).toHaveCount(0)
    await expect(page.getByTestId('rail-group-工位')).toHaveCount(0)

    // 左栏静态条目只剩设置一枚 (会话列表是内嵌 Sidebar, 不算 rail-item)
    await expect(page.locator('.module-rail .rail-item')).toHaveCount(1)

    // ⭐ 几何关系: 设置固定在左栏底部 (在会话分组下方)
    const [a, b] = await Promise.all([convGroup.boundingBox(), settings.boundingBox()])
    expect(a, '会话分组应有布局盒').not.toBeNull()
    expect(b, '设置入口应有布局盒').not.toBeNull()
    expect(b!.y, '设置入口应在会话分组下方').toBeGreaterThan(a!.y)
  })

  test('⭐ 会话区域视觉融入左栏: 无独立底色 / 卡片边框 / 分隔线', async ({ page }) => {
    await page.goto('/')
    const embedded = page.getByTestId('sidebar-embedded')
    await expect(embedded).toBeVisible({ timeout: 20_000 })
    const styles = await embedded.evaluate((el) => {
      const cs = getComputedStyle(el)
      const section = el.querySelector('.chat-side-section')
      const secCs = section ? getComputedStyle(section) : null
      return {
        bg: cs.backgroundColor,
        boxShadow: cs.boxShadow,
        borderTop: cs.borderTopWidth,
        borderRight: cs.borderRightWidth,
        borderBottom: cs.borderBottomWidth,
        borderLeft: cs.borderLeftWidth,
        sectionBorderBottom: secCs?.borderBottomWidth ?? '',
      }
    })
    // 透明 ⇒ 直接承接 .module-rail 的玻璃底, 不另起一块白底卡片
    expect(styles.bg, '会话区域应透明融入侧栏背景').toBe('rgba(0, 0, 0, 0)')
    expect(styles.boxShadow, '会话区域不应自带卡片投影').toBe('none')
    for (const side of ['borderTop', 'borderRight', 'borderBottom', 'borderLeft'] as const) {
      expect(styles[side], `会话区域不应有 ${side}`).toBe('0px')
    }
    expect(styles.sectionBorderBottom, '内嵌态顶部区块不应有分隔线').toBe('0px')
  })

  test('⭐ 会话区域不显示滚动条、也不自成滚动面板（滚动归左栏主体，内容仍可滚）', async ({ page }) => {
    await page.goto('/')
    const embedded = page.getByTestId('sidebar-embedded')
    await expect(embedded).toBeVisible({ timeout: 20_000 })
    const st = await embedded.evaluate((el) => {
      const panelCs = getComputedStyle(el)
      const list = el.querySelector('.chat-side-scroll-list')
      const railBody = el.closest('.module-rail-body')
      if (!list || !railBody) return null
      return {
        maxHeight: panelCs.maxHeight,
        listOverflowY: getComputedStyle(list).overflowY,
        bodyOverflowY: getComputedStyle(railBody).overflowY,
        bodyScrollbarWidth: getComputedStyle(railBody).scrollbarWidth,
      }
    })
    expect(st, '拿不到会话列表或左栏主体').not.toBeNull()
    // 自然高度 + 列表不自建滚动 ⇒ 不是独立滚动面板
    expect(st!.maxHeight, '内嵌会话面板不应有高度上限').toBe('none')
    expect(st!.listOverflowY, '内嵌会话列表不应自己滚动').toBe('visible')
    // 滚动由左栏主体承担，滚动条被隐藏（scrollbar-width: none）但 overflow 仍为 auto ⇒ 可滚
    expect(st!.bodyOverflowY, '左栏主体必须仍可滚动（否则内容会被裁掉）').toBe('auto')
    expect(st!.bodyScrollbarWidth, '会话左栏应隐藏滚动条').toBe('none')
  })

  test('⭐ 折叠态: 头部与两枚入口不溢出（都在左栏内可点）', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 20_000 })
    await page.getByRole('button', { name: '折叠侧栏' }).click()

    // 折叠后左栏只剩 64px ⇒ 元素挤一行必然被裁掉 ⇒ 这里钉住"都在框内"。
    const rail = await page.getByTestId('module-rail').boundingBox()
    expect(rail).not.toBeNull()
    for (const id of ['module-switch-knowledge', 'module-switch-workforce', 'rail-conversations-collapsed', 'rail-settings']) {
      const box = await page.getByTestId(id).boundingBox()
      expect(box, `${id} 应有布局盒`).not.toBeNull()
      expect(box!.x, `${id} 不应溢出左栏左边界`).toBeGreaterThanOrEqual(rail!.x - 1)
      expect(box!.x + box!.width, `${id} 不应溢出左栏右边界`).toBeLessThanOrEqual(rail!.x + rail!.width + 1)
    }
    // 折叠钮必须点得到（被裁掉就点不到, 侧栏再也展不开）
    const collapse = await page.getByRole('button', { name: '展开侧栏' }).boundingBox()
    expect(collapse).not.toBeNull()
    expect(collapse!.x + collapse!.width, '折叠钮不应溢出左栏右边界').toBeLessThanOrEqual(
      rail!.x + rail!.width + 1,
    )
  })

  test('折叠态只剩图标(有可访问名) —— 展开后文字回来', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('rail-group-会话')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('rail-settings')).toContainText('设置')

    // 折叠 —— 走真实按钮, 不是改 store
    await page.getByRole('button', { name: '折叠侧栏' }).click()

    // ⭐ 折叠后对话管理与设置**还在**(只是文字藏起来了): 折叠是省空间, 不是赶人走
    const conv = page.getByTestId('rail-conversations-collapsed')
    await expect(conv).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('rail-settings')).not.toContainText('设置')
    // 可访问名不能丢
    await expect(conv).toHaveAttribute('aria-label', '会话')
    await expect(page.getByTestId('rail-settings')).toHaveAttribute('aria-label', '设置')

    // 展开回来 → 会话列表本体回来
    await page.getByRole('button', { name: '展开侧栏' }).click()
    await expect(page.getByTestId('rail-group-会话')).toBeVisible()
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible()
  })

  test('虚拟员工模块工位组点员工 → 进的是**那个员工**的工作台', async ({ page }) => {
    await page.goto('/')
    await gotoModule(page, 'workforce')
    await page.getByTestId('rail-employee-hr_assistant').click()

    // 落地标志 = 该员工工作台的头像/名字, 而不是"某个工作台"
    await expect(page.getByTestId('chat-empty-welcome')).toBeVisible({ timeout: 20_000 })

    // ⭐ 岗位锚点**从后端取**, 不写死关键词:
    //   岗位名会随产品迭代调整(实测 HR 岗的展示名是"HR 助理"、岗位是
    //   "人事行政专员", 并没有"人力"二字) —— 写死关键词会让这条用例
    //   在文案调整后变成"永远找不到人"的假红。
    //   真正要守的是"**点谁进谁**", 所以基准取自后端下发的那个员工。
    const expected = await page.evaluate(async () => {
      const token = localStorage.getItem('vrstaff_access_token')
      const resp = await fetch('/api/employees', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (!resp.ok) return null
      const body = await resp.json()
      const e = (body.employees ?? []).find(
        (x: { employee_id: string }) => x.employee_id === 'hr_assistant',
      )
      return e ? { name: e.display_name, title: e.title } : null
    })
    expect(expected, '拿不到 /api/employees 里 hr_assistant 的资料').toBeTruthy()

    // ⭐⭐ 8-W: 改成会重试的断言(工作台内容是异步写进来的)
    await expect(
      page.locator('body'),
      `工作台里没有该员工的名字「${expected!.name}」`,
    ).toContainText(expected!.name, { timeout: 20_000 })
    if (expected!.title) {
      await expect(
        page.locator('body'),
        `工作台里没有该员工的岗位「${expected!.title}」`,
      ).toContainText(expected!.title, { timeout: 20_000 })
    }
  })

  test('虚拟员工模块工位组点主管 → 进主管首页(不是某个员工的工作台)', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'chief')
    await expect(page.getByTestId(CHIEF_HOME)).toBeVisible({ timeout: 20_000 })
  })

  test('⭐⭐ 设置页承载知识库侧其余入口: 三个分组 + 可折叠展开 (会话在左栏, 虚拟员工不在这里)', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)

    for (const id of ['documents', 'knowledge', 'system']) {
      await expect(page.getByTestId(`settings-group-${id}`)).toBeVisible({ timeout: 20_000 })
    }
    await expect(page.getByTestId('settings-group-conversations')).toHaveCount(0)
    await expect(page.getByTestId('settings-group-workforce')).toHaveCount(0)
    // 会话（对话管理）只在左栏，不在设置页里重复出现
    await expect(page.getByTestId('sidebar-embedded')).toBeVisible()
    await expect(page.locator('[data-testid="settings-page"] [data-testid="sidebar-embedded"]')).toHaveCount(0)
    // 组内的动态列表 / 静态入口 / 抽屉入口都在设置页里
    await expect(page.getByTestId('rail-document-manager')).toBeVisible()
    await expect(page.getByTestId('rail-graph')).toBeVisible()
    await expect(page.getByTestId('settings-entry-ontology')).toBeVisible()
    await expect(page.getByTestId('settings-entry-drawer-retrieval-config')).toBeVisible()
    await expect(page.getByTestId('settings-entry-extensions')).toBeVisible()
    await expect(page.getByTestId('settings-entry-admin')).toBeVisible()
    // 虚拟员工是并列模块, 入口不在设置页
    for (const id of [
      'rail-office',
      'rail-chief',
      'rail-employees',
      'settings-entry-orchestration',
      'settings-entry-approvals',
      'settings-entry-observability',
    ]) {
      await expect(page.getByTestId(id), `${id} 不该出现在设置页`).toHaveCount(0)
    }

    // 折叠 / 展开走真实按钮 (aria-expanded 同步)
    const toggle = page.getByTestId('settings-group-toggle-documents')
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(page.getByTestId('rail-document-manager')).toHaveCount(0)
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await expect(page.getByTestId('rail-document-manager')).toBeVisible()
  })

  test('⭐⭐ 知识库侧设置页保持设置选中; 切到虚拟员工模块后不误高亮设置, 切回知识库记住设置页', async ({ page }) => {
    await page.goto('/')

    // 设置页 → 本体 (知识库侧页面, 仍归设置区域)
    await openSettings(page)
    await page.getByTestId('settings-entry-ontology').click()
    await expect(page.getByTestId('settings-page')).toHaveCount(0, { timeout: 20_000 })
    await expect(page.getByTestId('rail-settings')).toHaveAttribute('aria-current', 'page')

    // 回知识问答画布 (通过左栏对话管理) → 设置不再高亮
    await gotoChat(page)
    await expect(page.getByPlaceholder('输入您的问题...')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('rail-settings')).not.toHaveAttribute('aria-current', 'page')

    // 再进设置页 → 仍能回设置
    await page.getByTestId('rail-settings').click()
    await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 20_000 })

    // 切到虚拟员工模块 → 用虚拟员工自己的导航, 左栏「设置」不误高亮
    await gotoModule(page, 'workforce')
    await expect(page.getByTestId('rail-office')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('rail-office')).toHaveAttribute('aria-current', 'page')
    await expect(page.getByTestId('rail-settings')).not.toHaveAttribute('aria-current', 'page')

    // 切回知识库模块 → 记住最后画布仍是设置页
    await gotoModule(page, 'knowledge')
    await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('rail-settings')).toHaveAttribute('aria-current', 'page')
  })
})

// ============================================================
// 二、顶栏瘦身（只剩品牌 + 用户菜单）
// ============================================================

test.describe('顶栏瘦身（浏览器级）', () => {
  test('⭐ 顶栏不再承担导航 —— 六大一级页 / 次级下拉 / 主题钮都撤了', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('topnav')).toBeVisible({ timeout: 20_000 })

    // ⚠️ 这些组件是被**删除**的(不是 CSS 隐藏), 所以断言"不存在"是对的。
    //   若将来它们改成"隐藏"而不是"删除", 这条断言会假红 —— 那时该改断言。
    for (const id of [
      'topnav-employees',
      'topnav-chat',
      'topnav-orchestration',
      'topnav-docs',
      'topnav-observability',
      'topnav-approvals',
      'topnav-secondary',
      'theme-toggle',
    ]) {
      await expect(page.getByTestId(id), `顶栏不该再有 ${id}`).toHaveCount(0)
    }
  })

  test('⭐ 顶栏的品牌位还在(不是把外壳整个删了)', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('topnav')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('module-rail')).toBeVisible()
  })
})

// ============================================================
// 三、主管首页（ChiefHome）
// ============================================================

test.describe('主管首页（浏览器级）', () => {
  test('渲染出身份卡 / 能力条 / 团队速览三个区块', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'chief')

    await expect(page.getByTestId('chief-hero')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('chief-abilities')).toBeVisible()
    // 团队速览是**数据驱动**的: 名册没到时不渲染, 到了就渲染
    // ⚠️⭐⭐ 8-Y 改判: 这句注释原来只说了"数据驱动",
    //   把「名册**取不到** ⇒ 整块消失」也一起写成了契约 ——
    //   而那正是本批修掉的缺陷 (沉默的失败: 既没有「取不到」也没有「没有」)。
    //   ⇒ 现在名册取不到时那一节**仍在**, 但改说「取不到」+ 给重试
    //     (见 fetchState.spec.ts 的 8-Y 用例)。
    await expect(page.getByTestId('chief-team-section')).toBeVisible({ timeout: 20_000 })
    // 能力条必须恰好四条(派单/咨询/综合作答/过程留痕) —— 少一条就是能力被删了
    // ⭐ 2026-11-19 批次 UX-v3 (设计 P0-9): 三条 → 四条 (与列数 token --card-cols 对齐)
    await expect(page.getByTestId('chief-abilities').locator('> div')).toHaveCount(4)
  })

  test('⭐ 团队卡片点击 → 落到**该员工**的工作台', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'chief')
    await expect(page.getByTestId('chief-team-section')).toBeVisible({ timeout: 20_000 })

    await page.getByTestId('chief-member-hr_assistant').click()

    // 落地必须是"销售"这个岗位, 而不是随便某个员工
    await expect(page.getByTestId('chat-empty-welcome')).toBeVisible({ timeout: 20_000 })
    await expect(page.locator('body')).toContainText('HR 助理')
  })

  test('快捷入口「任务台」→ 真的落到任务台', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'chief')
    await expect(page.getByTestId('chief-quicklink-tasks')).toBeVisible({ timeout: 20_000 })

    await page.getByTestId('chief-quicklink-tasks').click()
    await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
  })

  test('⭐ 常见问题点击 → 落到对话视图, 且问题**真的被带过去并发出去了**', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'chief')

    // 常见问题区是数据驱动(profile 的建议词): 没有就不渲染, 有了就必须能点
    const section = page.getByTestId('chief-suggestions-section')
    await expect(section).toBeVisible({ timeout: 20_000 })

    // 取第一个建议词的**可见文案** —— 用它当断言基准, 不写死具体问题
    // ⭐⭐ 8-W: 改成会重试的断言(建议词是**数据驱动**的, 渲染是异步的)
    const first = section.locator('[data-testid^="chief-suggestion-"]').first()
    // ⭐⭐⭐ 8-W 实测踩到: 取文案**必须在点击之前**。
    //   点下去视图就切到 chat ⇒ 主管首页被**卸载** ⇒ 那张卡片不再是渲染态
    //   ⇒ 此时再读它的 innerText 只会读到**空串**(元素已卸载, 连文本都没了)
    //   ⇒ 症状 = expect.poll 超时 20s, 而真因是"读取的时机被改错了"。
    //   ⇒ 正确形态: 先用**会重试**的读把文案取到手(此时元素还在),
    //     再点击, 再拿取到的文案去断言用户气泡。
    let label = ''
    await expect
      .poll(
        async () => {
          label = ((await first.innerText()) ?? '').trim()
          return label
        },
        { timeout: 20_000 },
      )
      .not.toBe('')

    await first.click()

    // ⭐ 落地必须是**主管对话视图**(chat)
    const input = page.getByPlaceholder('输入您的问题...')
    await expect(input).toBeVisible({ timeout: 20_000 })

    // ⭐⭐ 问题必须**真的被带过去并自动发出** —— 这条守的是"跳转两半"的原子性:
    //   pendingView + pendingQuestion 必须一次到位。只切了视图没带上问题,
    //   用户到了对话页还得自己再打一遍 —— 那就是"点了常见问题却什么都没发生"。
    //
    //   ⚠️ 断言的**不是输入框的值**: 主管首页的常见问题是**直接问出去**
    //   (ChatWindow 的 autoSendPending → 立即 sendMessage), 所以输入框
    //   发完就是空的 —— 问题落在**用户气泡**里, 不在输入框里。
    const userBubble = page.locator('.ant-bubble-content', { hasText: label }).first()
    await expect(userBubble).toBeVisible({ timeout: 30_000 })
    await expect(userBubble).toContainText(label)
  })

  test('「开始对话」→ 进主管对话, 输入框是空的(没被别的问题污染)', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'chief')
    await page.getByTestId('chief-start-chat').click()

    const input = page.getByPlaceholder('输入您的问题...')
    await expect(input).toBeVisible({ timeout: 20_000 })
    await expect(input).toHaveValue('')
  })
})

// ============================================================
// 四、通知 FAB（MessageDock → 纯通知入口）
// ============================================================

test.describe('通知入口（浏览器级）', () => {
  test('FAB 在, 点它开**通知抽屉**(不是展开浮层面板)', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByTestId('message-dock-fab')).toBeVisible({ timeout: 20_000 })

    await page.getByTestId('message-dock-fab').click()

    await expect(page.getByTestId('app-drawer-notification')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('notification-drawer')).toBeVisible()
  })

  test('⭐ 抽屉开着时 FAB 退场(不压在抽屉上)', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('message-dock-fab').click()
    await expect(page.getByTestId('app-drawer-notification')).toBeVisible({ timeout: 10_000 })

    // ⚠️ MessageDock 在抽屉打开时 **return null** ⇒ 元素是被移出 DOM 的,
    //   不是 CSS 隐藏 ⇒ 这里断言"不存在"而不是 toBeHidden()。
    await expect(page.getByTestId('message-dock-fab')).toHaveCount(0)
  })

  test('⭐⭐ 通知**不发生任何画布跳转**(本轮的核心语义)', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'orchestration')
    await expect(page.getByTestId('orch-description')).toBeVisible({ timeout: 20_000 })

    await page.getByTestId('message-dock-fab').click()
    await expect(page.getByTestId('app-drawer-notification')).toBeVisible({ timeout: 10_000 })

    // ⭐ 画布**没换** —— 通知只是"在旁边展开", 不替用户导航
    await expect(page.getByTestId('orch-description')).toBeVisible()
  })

  test('⭐ 通知抽屉完整落在视口内(不被 fixed 定位挤出屏幕)', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('message-dock-fab').click()
    const drawer = page.getByTestId('app-drawer-notification')
    await expect(drawer).toBeVisible({ timeout: 10_000 })

    const vp = page.viewportSize()!
    // ⭐⭐ 抽屉是**滑入**的 (antd 的 ant-drawer-panel-motion-right):
    //   动画期间 wrapper 还带着 translateX, 量出来的右边缘在视口之外 ——
    //   那是**动画还没结束**, 不是"抽屉跑出屏幕了"。
    //   ⇒ 用 poll 等它落位 (落位后若仍在视口外, poll 超时 ⇒ 红)。
    //   ⚠️ 不能用一次性 boundingBox 断言: 那是在量动画的中间帧。
    await expect
      .poll(
        async () => {
          const box = await drawer.boundingBox()
          return box ? box.x + box.width : Number.NaN
        },
        { timeout: 10_000 },
      )
      .toBeLessThanOrEqual(vp.width)

    const box = await drawer.boundingBox()
    expect(box, '通知抽屉没有布局盒(可能被 display:none 藏了)').toBeTruthy()
    expect(box!.x, '通知抽屉左边缘跑出视口').toBeGreaterThanOrEqual(0)
    expect(box!.y, '通知抽屉上边缘跑出视口').toBeGreaterThanOrEqual(0)
    expect(box!.y + box!.height, '通知抽屉下边缘跑出视口').toBeLessThanOrEqual(vp.height)
  })

  test('⭐⭐ 抽屉是**非模态**的 —— 开着的时候左栏照样能点(切模块不被遮罩堵死)', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('message-dock-fab').click()
    await expect(page.getByTestId('app-drawer-notification')).toBeVisible({ timeout: 10_000 })

    // ⭐ antd Drawer 默认带全屏遮罩, 它会拦掉左栏点击 ⇒
    //   "打开抽屉 → 想切模块"这条路被堵死。本轮 IA 的意义就是让切换变便宜,
    //   一个遮罩就能把它堵回去 ⇒ mask={false}。
    await page.getByTestId('rail-settings').click({ timeout: 10_000 })
    await expect(page.getByTestId('settings-page')).toBeVisible({ timeout: 10_000 })
  })
})

// ============================================================
// 五、全局抽屉（AppDrawer）—— 详情一律走右抽屉
// ============================================================

test.describe('全局抽屉（浏览器级）', () => {
  test('⭐ 设置页 → 文档管理 → 右抽屉(不是换画布)', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)
    await page.getByTestId('rail-document-manager').click()

    await expect(page.getByTestId('app-drawer-document')).toBeVisible({ timeout: 15_000 })
    // 画布**没换** —— 仍然是设置页
    await expect(page.getByTestId('settings-page')).toBeVisible()
  })

  test('⭐ 设置页 → 知识图谱 → 70vw 宽抽屉', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)
    await page.getByTestId('rail-graph').click()

    const drawer = page.getByTestId('app-drawer-graph')
    await expect(drawer).toBeVisible({ timeout: 20_000 })

    // ⭐ 宽度契约: 图谱要 70vw —— G6 画布塞不进窄抽屉
    const box = await drawer.boundingBox()
    const vp = page.viewportSize()!
    expect(box, '图谱抽屉没有布局盒').toBeTruthy()
    expect(
      box!.width / vp.width,
      `图谱抽屉宽度 ${box!.width}px 不是视口的 70% (${vp.width}px)`,
    ).toBeGreaterThan(0.6)
  })

  test('⭐ 设置页 → 检索配置 → 检索配置抽屉', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)
    await page.getByTestId('settings-entry-drawer-retrieval-config').click()

    await expect(page.getByTestId('app-drawer-retrieval-config')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByTestId('retrieval-config')).toBeVisible()
  })

  test('⭐ 演示档控件必须挂 DemoBadge —— 把演示数据当真实数据展示比不展示更糟', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)
    await page.getByTestId('settings-entry-drawer-retrieval-config').click()

    const panel = page.getByTestId('retrieval-config')
    await expect(panel).toBeVisible({ timeout: 15_000 })

    // 模型服务商 / 检索权重 是演示档(后端无对应端点) ⇒ 必须有角标
    expect(
      await panel.getByTestId('demo-badge').count(),
      '检索配置抽屉里有演示态控件但没挂 DemoBadge',
    ).toBeGreaterThan(0)
  })

  test('开关能真的切换状态(不是装饰)', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)
    await page.getByTestId('settings-entry-drawer-retrieval-config').click()

    const sw = page.getByTestId('overview-perm-switch')
    await expect(sw).toBeVisible({ timeout: 15_000 })

    const isOn = () => sw.getAttribute('class')
    const before = await isOn()
    await sw.click()
    await expect.poll(isOn, { timeout: 10_000 }).not.toBe(before)
  })

  test('模型服务商选择器能选到别的档位', async ({ page }) => {
    await page.goto('/')
    await openSettings(page)
    await page.getByTestId('settings-entry-drawer-retrieval-config').click()

    const select = page.getByTestId('overview-provider-select')
    await expect(select).toBeVisible({ timeout: 15_000 })

    // 打开下拉 —— antd Select 的 trigger 是 .ant-select-selector
    await select.locator('.ant-select-selector').click()
    await page.getByTitle('OpenAI 兼容端点').click()

    // 选中后选择器里应显示该档位的名字
    await expect(select).toContainText('OpenAI 兼容端点', { timeout: 10_000 })
  })
})

// ============================================================
// 六、深链视图（页签承载, 画布不变）
// ============================================================

test.describe('深链视图（浏览器级）', () => {
  test('⭐ 编排页的「任务台」页签: 画布仍是编排页, 只是激活了页签', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'tasks')

    // ⭐ 断言的是「**页签被选中**」这个性质, 不是"某个元素存在":
    //   antd Segmented 的真实 radio input 是**视觉隐藏**的 (opacity:0),
    //   可见的是它旁边的 label —— 所以 toBeVisible() 对 radio 恒假。
    //   toBeChecked() 才是这条用例真正要守的东西: 深链把页签切过去了。
    await expect(page.getByRole('radio', { name: /^任务台/ })).toBeChecked({ timeout: 20_000 })
    // ⭐ 编排页的页签条还在 —— 证明"画布没换, 只切了页签"
    await expect(page.locator('.ant-segmented-item', { hasText: 'ActionBus 审计流水' })).toBeVisible()
    // ⭐⭐ 2026-12-05 切片 1 (SPEC 决策 60): DAG 画布已删除 ⇒ 画布图例不存在。
    await expect(page.getByTestId('dag-legend')).toHaveCount(0)
  })

  test('⭐ 观测页的「运行大盘」页签: 画布仍是观测页', async ({ page }) => {
    await page.goto('/')
    await gotoView(page, 'dashboard')

    await expect(page.getByRole('radio', { name: '运行大盘' })).toBeChecked({ timeout: 20_000 })
    // Trace 面板(观测页的第一个页签)不该在 —— 说明确实切到了大盘页签
    await expect(page.getByTestId('trace-summary')).toHaveCount(0)
  })
})
