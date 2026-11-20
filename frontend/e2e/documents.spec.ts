/**
 * ============================================================
 * documents.spec.ts — 知识库 · 文档链（浏览器级）
 * ============================================================
 *
 * 为什么要有这一份:
 *   2026-10-29 双模块 IA 重塑把文档从"一个独占页面的 7 列表格"改成了
 *   **左栏列表 + 右抽屉两个入口**:
 *     · 左栏点某份文档 → 抽屉里是**单文档详情** (DocumentDetailPanel)
 *     · 左栏点「文档管理」→ 抽屉里是**总表** (DocumentManager)
 *   两个入口共用同一套权限编辑与删除动作(documentActions.ts / DocumentPermissionModal.tsx),
 *   而这两个组件**在改动之前**:
 *     · vitest 里零引用 (grep 全仓: DocumentDetailPanel / DocumentPermissionModal /
 *       documentActions 三个名字在 frontend/tests 与 frontend/e2e 里都没有出现过)
 *     · 浏览器级也零覆盖 —— 旧的 docs.spec.ts 只测"上传后出现在列表里",
 *       从没点开过任何一份文档
 *   ⇒ 一条"两处入口必须一致"的契约, 一处都没人守。
 *
 * ⚠️ 这份用例**不依赖向量检索**:
 *   导入流水线的终态在两种环境下都可达 ——
 *     · 模型可用 → status=ok
 *     · 模型不可用(本机常态) → status=error, 并带**明确**的 error_msg
 *   断言因此写成"**终态必须与后端一致**"而不是"必须成功导入",
 *   这样它在两种环境里守的是同一条契约(界面不许偏离后端真相)。
 *
 * ⚠️ 夹具文档用 API 造 (e2e/api.ts), 被测行为全部走真实 UI。
 */

import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoModule } from './nav'
import { apiDocuments, uploadProbeDocument, deleteProbeDocument, type ProbeDocument } from './api'

test.use({ storageState: AUTH_STATE_PATH })
test.describe.configure({ timeout: 180_000 })

/** 本文件专用前缀 —— 与 docs.spec.ts 的 e2e-probe-* 分开, 收尾互不误伤。 */
const PREFIX = 'e2e-docchain-'
/** 一段正文, 够被切块, 避免"空文档导入成功但检索不到"的歧义。 */
const BODY = [
  '# 文档链探针',
  '',
  '唯一标识串: ZEBRAFISH-7391。',
  '',
  '## 报销流程',
  '',
  '1. 填写报销单',
  '2. 主管审批',
  '3. 财务复核',
].join('\n')

/** 进知识库模块 (左栏会渲染「会话」与「文档」两组)。 */
async function openKnowledge(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 30_000 })
  await gotoModule(page, 'knowledge')
  await expect(page.getByTestId('module-rail')).toBeVisible({ timeout: 10_000 })
}

/** 左栏里某份文档的条目。 */
function railItem(page: Page, docId: string) {
  return page.getByTestId(`rail-doc-${docId}`)
}

/**
 * 状态标签 → 显示文案的映射。
 * ⚠️ 这份映射抄自 DocumentRailGroup.statusText / DocumentManager.renderStatus,
 *   **故意抄一份**而不是 import —— 因为那两处本身就是"两份实现",
 *   本用例要守的正是"它们不许漂"。抄一份当**期望值**, 两处实现都变了它就会红。
 */
const STATUS_LABEL: Record<ProbeDocument['status'], string> = {
  processing: '导入中',
  ok: '就绪',
  partial: '部分',
  error: '失败',
}

test.describe('文档链 · 左栏列表（浏览器级）', () => {
  test('⭐ 文档进了左栏, 且状态标签与后端一致(两个独立来源交叉核对)', async ({ page, request }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    const item = railItem(page, doc.id)
    await expect(item, '文档没有出现在左栏列表里').toBeVisible({ timeout: 30_000 })

    // ⭐ 两个独立来源: 后端 status ↔ 界面上的 data-status 属性 + 显示文案。
    //   只断言"看得见某个标签"是弱断言 —— 它分不清"显示的是这一份的状态"
    //   与"显示的是上一份残留的状态"。
    const badge = item.locator('.rail-item-status')
    await expect(badge).toBeVisible({ timeout: 10_000 })
    await expect(badge).toHaveAttribute('data-status', doc.status)
    await expect(badge).toHaveText(STATUS_LABEL[doc.status])

    await deleteProbeDocument(request, doc.id)
  })

  test('⭐ 点左栏文档 → 抽屉开的是**单文档详情**, 不是总表', async ({ page, request }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    await railItem(page, doc.id).click()

    const detail = page.getByTestId('document-detail')
    await expect(detail, '抽屉里没有出现单文档详情').toBeVisible({ timeout: 20_000 })

    // ⭐ 反向断言: 总表的上传区必须**看不见**(不是"不存在" ——
    //   display:none 的元素仍在 DOM 里, 断言 count=0 会假红)。
    await expect(
      page.locator('.ant-upload-drag'),
      '抽屉里同时出现了总表的上传区 —— 两个入口的形态没分开',
    ).toBeHidden({ timeout: 10_000 })

    // 元信息必须真的来自这份文档 (类型取自后端, 不写死中文)
    await expect(detail).toContainText(doc.type.toUpperCase(), { timeout: 10_000 })

    await deleteProbeDocument(request, doc.id)
  })

  test('⭐ 详情面板的状态呈现必须与后端一致(失败要说出原因)', async ({ page, request }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    await railItem(page, doc.id).click()
    const detail = page.getByTestId('document-detail')
    await expect(detail).toBeVisible({ timeout: 20_000 })

    // ⭐⭐ 契约: 详情面板必须复述后端的 status。
    //   后端说 error 却只显示"0 块 · 0 实体 · 0 关系" = 把一次失败
    //   演成"文档是空的" —— 用户既不知道失败了, 更不知道为什么。
    //   (总表那一档是显示 error_msg 的, 两处不一致本身就是缺陷。)
    if (doc.status === 'error') {
      await expect(detail, '导入失败的文档, 详情面板没有显示"失败"').toContainText('失败', {
        timeout: 10_000,
      })
      const reason = (doc.error_msg ?? '').trim()
      expect(reason, '后端没给失败原因 —— 那本身就是另一个问题').not.toBe('')
      await expect(detail, '详情面板没有显示后端给的失败原因').toContainText(reason.slice(0, 24), {
        timeout: 10_000,
      })
    } else {
      // 成功档: 详情必须显示分块数 (与后端一致), 而不是笼统的"完成"
      await expect(detail).toContainText(`${doc.chunk_count} 块`, { timeout: 10_000 })
    }

    await deleteProbeDocument(request, doc.id)
  })
})

test.describe('文档链 · 权限编辑（浏览器级）', () => {
  test('⭐ 权限弹窗灌入文档**当前**权限, 改一项后访问范围预览跟着变', async ({
    page,
    request,
  }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    await railItem(page, doc.id).click()
    await page.getByTestId('document-edit-permission').click()

    // ⚠️ 必须按**可访问名**定位弹窗: 抽屉本身也是 role=dialog,
    //   page.getByRole('dialog') 会命中两个元素 → strict mode violation。
    const modal = page.getByRole('dialog', { name: /编辑权限/ })
    await expect(modal).toBeVisible({ timeout: 15_000 })

    // 密级必须是文档**当前**的值 (后端给什么就显示什么, 不是显示默认值)。
    // ⚠️ 下拉显示的是**选项文案**(如 "公开 (public) — 所有用户可读"),
    //   不是裸值 —— 断言要落在选项文案里的那个 token 上。
    // ⚠️ 弹窗里有三个 Select, 顺序固定为: 1.5 团队归属 / 2. 密级 / 3. 文档状态。
    const securitySelect = modal.locator('.ant-select').nth(1)
    const security = doc.security_level ?? 'public'
    await expect(
      securitySelect,
      '密级下拉没有显示文档的当前密级',
    ).toContainText(`(${security})`, { timeout: 10_000 })

    // 可见性开关: 切到"私密" → 访问范围预览必须多出"不可见"的说明
    // ⚠️ 2026-11-20 修正: 原来用的是旧的前缀选择器(docperm-box-p 前缀) ——
    //   批次 UX-v5 的设计 P2-1 把那条 codemod 类名改成了 docperm-panel
    //   ⇒ 旧选择器再也匹配不到东西 ⇒ 这条用例从那批起一直是红的。
    const preview = modal.locator('.docperm-panel')
    await expect(preview, '没有访问范围预览区').toBeVisible({ timeout: 10_000 })
    // ⭐⭐ 8-W: 切开关之后 React 要重新渲染预览区 ——
    //   "读一次再判"会在重渲染之前读到**旧文本** ⇒ 假红("预览没变化")。
    //   ⇒ 用会重试的 poll 等它**真的变了**。
    const before = (await preview.innerText()) || '' // e2e-allow: 取基线文本(改动前的快照)

    await modal.locator('.ant-switch').first().click()
    await expect
      .poll(
        async () => (await preview.innerText()) || '',
        { timeout: 15_000 },
      )
      .not.toBe(before)
    await expect(preview).toContainText('不可见', { timeout: 10_000 })

    await deleteProbeDocument(request, doc.id)
  })

  test('⭐ 保存权限 → 后端真的落库(界面说改了, 数据库没改就是没改)', async ({
    page,
    request,
  }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    await railItem(page, doc.id).click()
    await page.getByTestId('document-edit-permission').click()
    const modal = page.getByRole('dialog', { name: /编辑权限/ })
    await expect(modal).toBeVisible({ timeout: 15_000 })

    // 改密级 → confidential (与默认值 public 不同, 便于确认真的写进去了)
    // ⚠️ 必须点**密级**那个 Select(第 2 个), 点第 1 个会打开"团队归属"的下拉,
    //   里面根本没有密级选项 —— 而 Playwright 的 action 默认**没有超时**,
    //   一个找不到的选项会一直等到整条用例超时(实测 3 分钟), 而不是立刻报错。
    const securitySelect = modal.locator('.ant-select').nth(1)
    await securitySelect.click()
    const confidential = page
      .locator('.ant-select-dropdown .ant-select-item-option')
      .filter({ hasText: 'confidential' })
      .first()
    await expect(confidential, '密级下拉里没有 confidential 选项').toBeVisible({ timeout: 15_000 })
    await confidential.click()

    await modal.getByRole('button', { name: /保\s*存/ }).click()
    await expect(modal, '保存后弹窗没有关闭').toBeHidden({ timeout: 15_000 })

    // ⭐ 第二个独立来源: 后端 documents 表里的真值
    const after = (await apiDocuments(request)).find((d) => d.id === doc.id)
    expect(after, '文档从后端消失了').toBeTruthy()
    expect(after!.security_level, '后端没落库 —— 界面只是演了一下').toBe('confidential')

    await deleteProbeDocument(request, doc.id)
  })

  /**
   * ⭐⭐ 批次 8-S: 权限弹窗的**第三个 Select (文档状态 / doc_status)** 此前零覆盖。
   *
   * 为什么它值得一条:
   *   `doc_status` 不是装饰字段 —— `archived` 有**真实业务后果**
   *   (「不进检索, 仅 admin 可查」), 而前两个 Select 的覆盖是在 8-Q 才补上的,
   *   第三个一直没人点过 ⇒ "界面上有、能不能改、改了会不会落库" 全是未知。
   *
   * ⚠️ 弹窗里有三个 Select, 顺序固定为: 1.5 团队归属 / 2. 密级 / 3. 文档状态。
   *   ⚠️ Playwright 的 action 默认**没有超时** —— 找不到的选项会一路等到
   *     整条用例超时(实测 3 分钟), 所以每一步都显式给 timeout。
   */
  test('⭐ 文档状态 (第 3 个 Select) 改成已归档 → 后端真的落库', async ({ page, request }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    await railItem(page, doc.id).click()
    await page.getByTestId('document-edit-permission').click()
    const modal = page.getByRole('dialog', { name: /编辑权限/ })
    await expect(modal).toBeVisible({ timeout: 15_000 })

    const statusSelect = modal.locator('.ant-select').nth(2)
    await expect(
      statusSelect,
      '权限弹窗里没有第三个 Select (文档状态)',
    ).toBeVisible({ timeout: 10_000 })
    await statusSelect.click()

    const archived = page
      .locator('.ant-select-dropdown .ant-select-item-option')
      .filter({ hasText: 'archived' })
      .first()
    await expect(archived, '文档状态下拉里没有 archived 选项').toBeVisible({ timeout: 15_000 })
    await archived.click()

    await modal.getByRole('button', { name: /保\s*存/ }).click()
    await expect(modal, '保存后弹窗没有关闭').toBeHidden({ timeout: 15_000 })

    // ⭐ 第二个独立来源: 后端 documents 行里的 doc_status 真值
    const after = (await apiDocuments(request)).find((d) => d.id === doc.id)
    expect(after, '文档从后端消失了').toBeTruthy()
    expect(
      after!.doc_status,
      '后端没落库 —— 界面只是演了一下 (文档状态是个真字段, 不是装饰)',
    ).toBe('archived')

    await deleteProbeDocument(request, doc.id)
  })
})

test.describe('文档链 · 删除（浏览器级）', () => {
  test('⭐ 删除走二次确认, 确认后文档从左栏消失', async ({ page, request }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)
    const item = railItem(page, doc.id)
    await expect(item).toBeVisible({ timeout: 30_000 })
    await item.click()
    await page.getByTestId('document-delete').click()

    const confirmBar = page.locator('.ant-modal-confirm-btns')
    await expect(confirmBar, '删除没有二次确认').toBeVisible({ timeout: 15_000 })
    await confirmBar.locator('button').filter({ hasText: /删\s*除/ }).click()

    // 消失的判据用**集合总数**: 活定位器 .first() 删完会重新解析到下一条。
    await expect(railItem(page, doc.id)).toHaveCount(0, { timeout: 30_000 })

    // 后端也真的没了 (第二个独立来源)
    const left = (await apiDocuments(request)).find((d) => d.id === doc.id)
    expect(left, '后端还留着这份文档 —— 只是前端把它藏了').toBeFalsy()
  })

  test('⭐ 总表与详情两个删除入口, 后果描述必须一字不差', async ({ page, request }) => {
    const name = `${PREFIX}${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, BODY)

    await openKnowledge(page)

    // ---- 入口 A: 总表里的删除按钮 ----
    await page.getByTestId('rail-document-manager').click()
    const table = page.getByTestId('app-drawer-document')
    await expect(table).toBeVisible({ timeout: 20_000 })
    const row = table.getByRole('row').filter({ hasText: name }).first()
    await expect(row, '总表里没有这份文档').toBeVisible({ timeout: 20_000 })
    await row.getByTitle('删除').click()

    // ⭐⭐ 8-W: 确认框是**点击之后才渲染**的 ⇒ 先等它真的出现再读,
    //   否则会读到一个还没挂上去的壳(症状: 两个入口的描述"不一样")。
    const confirmBox = page.locator('.ant-modal-confirm-content')
    await expect(confirmBox, '删除确认框没出现').toBeVisible({ timeout: 15_000 })
    const confirmTextA = ((await confirmBox.innerText()) || '').trim() // e2e-allow: 确认框出现后取的快照(用于两入口比对)
    await page.locator('.ant-modal-confirm-btns button').filter({ hasText: /取\s*消/ }).click()
    await expect(page.locator('.ant-modal-confirm-btns')).toBeHidden({ timeout: 10_000 })

    // ---- 入口 B: 单文档详情里的删除按钮 ----
    await railItem(page, doc.id).click()
    await page.getByTestId('document-delete').click()
    await expect(confirmBox, '删除确认框没出现').toBeVisible({ timeout: 15_000 })
    const confirmTextB = ((await confirmBox.innerText()) || '').trim() // e2e-allow: 确认框出现后取的快照(用于两入口比对)
    await page.locator('.ant-modal-confirm-btns button').filter({ hasText: /取\s*消/ }).click()

    // ⭐⭐ documentActions.ts 存在的全部理由就是"两处各写一份就会漂"。
    //   删除会连带清理向量分块、图谱节点并重建 BM25 索引 —— 后果描述不一致,
    //   用户在总表点删除和在详情页点删除看到的"会发生什么"不一样。
    expect(
      confirmTextB,
      `两个删除入口的后果描述不一致:\n总表: ${confirmTextA}\n详情: ${confirmTextB}`,
    ).toBe(confirmTextA)
    expect(confirmTextA, '后果描述是空的 —— 用户不知道删除会连带做什么').not.toBe('')

    await deleteProbeDocument(request, doc.id)
  })
})

test.describe('文档链 · 收尾（浏览器级）', () => {
  test('收尾: 清掉本文件所有探针文档', async ({ request }) => {
    const leftovers = (await apiDocuments(request)).filter((d) => d.name.startsWith(PREFIX))
    for (const doc of leftovers) {
      const out = await deleteProbeDocument(request, doc.id)
      expect(
        out.status,
        `删不掉探针文档 ${doc.name} (${doc.id}): ${out.body}`,
      ).toBe(200)
    }
    const left = (await apiDocuments(request)).filter((d) => d.name.startsWith(PREFIX))
    expect(left.map((d) => d.name), '还有探针文档残留').toEqual([])
  })
})
