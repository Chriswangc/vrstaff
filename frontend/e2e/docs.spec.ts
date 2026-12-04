/**
 * ============================================================
 * docs.spec.ts — 知识库：上传 / 导入状态 / 预览 / 删除（浏览器级）
 * ============================================================
 *
 * 这是唯一一条**会真的写存储**的浏览器用例, 因此它的写法也最克制:
 *
 * ⚠️ 隔离边界要说清楚 —— E2E 后端只隔离了 SQLite / 上传目录 / BM25 索引,
 *   **Milvus 与 Neo4j 仍是与开发实例共享的那一套**(compose 里就一个容器)。
 *   所以上传会在共享图谱里留下分块与实体节点。这不是疏忽而是现状,
 *   代价是: 用例失败时可能残留一份 e2e-* 文档。因此
 *   1) 文件名固定带 `e2e-probe-` 前缀, 便于事后辨认与清理;
 *   2) 删除步骤放在**独立用例**里, 前一个用例失败也不会连带删不掉;
 *   3) 收尾用例负责兜底删除 —— 宁可多删一次, 不要在共享存储里留垃圾。
 *
 * ⚠️ 为什么导入要等到"已完成"再断言, 而不是看到行出现就算过:
 *   导入跑在后台线程, 行一出现就是 `processing`。此时"看起来能用"的文档
 *   其实还搜不到(分块还没写进 Milvus), 而且 delete 按钮是被禁用的。
 *   只断言"行出现了"的用例会放过"永远卡在导入中"这种真实故障 ——
 *   本项目已经因为下游停摆踩过一次(文档卡在 processing 且删不掉)。
 */

import { test, expect, type Page } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiDocuments, uploadProbeDocument, deleteProbeDocument } from './api'

test.use({ storageState: AUTH_STATE_PATH })

/** 上传会触发首次模型冷加载, 预算给足。 */
test.describe.configure({ timeout: 300_000 })

const PROBE_PREFIX = 'e2e-probe-'
/**
 * ⚠️ 每条用例用**各自不同**的文件名。
 *   之前三条都用同一个名字: 于是列表里出现 N 行同名文档, 收尾那条
 *   `toHaveCount(0)` 永远不成立(还有别的行没删), 而且失败信息指向"删不掉",
 *   真因是"同名残留"。同名还会让 `filter({hasText})` 命中错误的那一行。
 */
const NAME_UPLOAD = `${PROBE_PREFIX}a.md`
const NAME_STATUS = `${PROBE_PREFIX}b.md`

/**
 * ⭐ 导入要用嵌入模型, 因此与对话用例共用同一个开关。
 * ⚠️⚠️ 但**不是**同一个开关 (2026-10-29 浏览器级回归修正):
 *   旧写法用 `E2E_RETRIEVAL_AVAILABLE`(向量召回能不能用) 来决定文档用例跑不跑,
 *   理由是"读不动权重时文档会永远停在导入中"。
 *   ⭐ 浏览器级实测: 那只**部分**成立 ——
 *     · 模型没挂载时(本机常态: 内存门槛拦下挂载), 嵌入模型目录不存在 →
 *       流水线**快速失败** → status=error, 一样到得了终态;
 *     · 只有"模型已挂载但权重读不动"才会真的卡在导入中。
 *   ⇒ 于是旧写法白扔了三���覆盖, 尤其包括**收尾**那条 ——
 *     它是唯一负责删掉探针文档的用例, 一 skip, 探针文档就永远留在
 *     **共享的** Milvus/Neo4j 里(隔离目录删不到)。
 *   ⇒ 改用 globalSetup 的 `E2E_IMPORT_REACHES_TERMINAL`(精确判据:
 *     导入能不能到终态), 见 globalSetup.ts 里的推导。
 */
const IMPORT_REACHES_TERMINAL = process.env.E2E_IMPORT_REACHES_TERMINAL === '1'
const SKIP_REASON =
  '模型已挂载但权重读不动 → 导入会永远停在"导入中", 达不到终态。' +
  ' 属环境问题, 非产品缺陷(只有这一种环境才需要 skip)。'
/** 一段足够被切块的正文, 避免"空文档导入成功但检索不到"的歧义。 */
const PROBE_BODY = [
  '# E2E 上传探针',
  '',
  '本文档由 Playwright 浏览器级回归自动上传, 用于验证导入流水线。',
  '唯一标识串: ZEBRAFISH-7391。',
  '',
  '## 报销流程',
  '',
  '1. 填写报销单',
  '2. 主管审批',
  '3. 财务复核',
].join('\n')

/** 进知识库视图。 */
async function openDocs(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'docs')
  await expect(page.locator('.ant-upload-drag')).toBeVisible({ timeout: 20_000 })
}

/** 通过 Dragger 底下的真实 file input 上传(antd 的 accept 只是文件选择器过滤, 与后端无关)。 */
async function uploadProbe(page: Page, name: string, body: string): Promise<void> {
  await page.locator('input[type="file"]').setInputFiles({
    name,
    mimeType: 'text/markdown',
    buffer: Buffer.from(body, 'utf-8'),
  })
}

test.describe('知识库（浏览器级）', () => {
  test('知识库视图渲染出上传区与表格骨架 (PRD F-06: 三列, 类型收进第二行)', async ({ page }) => {
    await openDocs(page)
    // 表头是"这一屏到底有哪些列"的唯一真相源
    // ⚠️ 2026-11-20 修正: 这条用例还在断言旧的 7 列结构(类型是独立列),
    //   而批次 UX-v4 的 PRD F-06 已把表格收窄成 3 列
    //   (文件名 / 状态 / 操作; 类型 · 大小 · 导入时间 · 失败原因 收进文件名列第二行)。
    //   ⇒ 断言跟着**产品口径**走: 三列在, 类型**不在**独立列。
    for (const col of ['文件名', '状态', '操作']) {
      await expect(page.getByRole('columnheader', { name: col })).toBeVisible({ timeout: 15_000 })
    }
    await expect(
      page.getByRole('columnheader', { name: '类型' }),
      '类型又变回独立列了 (PRD F-06: 类型收进文件名列第二行)',
    ).toHaveCount(0)
  })

  test('类型信息收进文件名列的第二行, 省略号也不让信息静默丢失 (PRD F-06 / F-10-b)', async ({
    page,
    request,
  }) => {
    const name = `${PROBE_PREFIX}c-${Date.now()}.md`
    const doc = await uploadProbeDocument(request, name, PROBE_BODY)
    await openDocs(page)
    const row = page.getByRole('row').filter({ hasText: name }).first()
    await expect(row, '上传的文档没出现在列表里').toBeVisible({ timeout: 60_000 })
    // 第二行: 类型 · 大小 · (失败原因)
    const meta = row.locator('.doc-name-cell-meta')
    await expect(meta, '文件名列第二行没有 meta 行 (类型/大小 去哪了?)').toBeVisible({
      timeout: 10_000,
    })
    await expect(meta, '第二行里没有类型').toContainText('MARKDOWN')
    // 完整信息进 title ⇒ 省略号不会让信息**静默**丢失 (F-10-b 同款纪律)
    await expect(row.locator('.doc-name-cell-text')).toHaveAttribute('title', /MARKDOWN/)
    await deleteProbeDocument(request, doc.id)
  })

  test('上传一个 markdown 后它出现在列表里', async ({ page }) => {
    test.skip(!IMPORT_REACHES_TERMINAL, SKIP_REASON)
    await openDocs(page)
    await uploadProbe(page, NAME_UPLOAD, PROBE_BODY)
    await expect(page.getByText(NAME_UPLOAD).first()).toBeVisible({ timeout: 60_000 })
  })

  test('⭐ 上传的文档最终落到终态, 且界面与后端说的**是同一件事**', async ({ page, request }) => {
    test.skip(!IMPORT_REACHES_TERMINAL, SKIP_REASON)
    await openDocs(page)
    await uploadProbe(page, NAME_STATUS, PROBE_BODY)

    // 行先到, 再等状态推进 —— 反过来会等不到(行还没建)
    const row = page.getByRole('row').filter({ hasText: NAME_STATUS }).first()
    await expect(row).toBeVisible({ timeout: 60_000 })

    // ⭐⭐ 终态判据不写死某句文案, 而是**与后端对齐**:
    //   总表的「状态」列按 renderStatus 的映射显示 ——
    //     ok → "完成" / partial → "部分成功" / error → **error_msg 原文**
    //   ⚠️ error 这一档显示的是**错误信息**而不是"失败"两个字,
    //     所以断言 /完成|部分成功|失败/ 是在赌错误信息里恰好有"失败"二字
    //     (实测那句 RuntimeError 里确实有 —— 但那是运气, 不是契约)。
    //   ⇒ 改成: 取后端真值, 按状态推出期望文案, 再与界面比。
    //
    // ⚠️⚠️ 必须**轮询等终态**, 不能读到第一次就断言:
    //   行一出现就是 status=processing (导入在后台跑), 那一刻读 API 拿到的
    //   当然是 "processing" ⇒ 断言"不是 processing"必然红。
    //   ⚠️ 这也是为什么这条断言必须对着**后端**读 —— 页面上那会儿还写着"导入中"。
    let server = (await apiDocuments(request)).find((d) => d.name === NAME_STATUS)
    expect(server, '后端列表里没有这份文档').toBeTruthy()
    for (let i = 0; i < 30 && server!.status === 'processing'; i++) {
      await new Promise((r) => setTimeout(r, 2000))
      server = (await apiDocuments(request)).find((d) => d.name === NAME_STATUS)
    }
    expect(
      server!.status,
      '导入卡在 processing —— 永远导不完(下游停摆)',
    ).not.toBe('processing')

    if (server!.status === 'ok') {
      await expect(row).toContainText('完成', { timeout: 120_000 })
    } else if (server!.status === 'partial') {
      await expect(row).toContainText('部分成功', { timeout: 120_000 })
    } else {
      const reason = (server!.error_msg ?? '').trim()
      expect(reason, '后端说失败了却没给原因').not.toBe('')
      await expect(row).toContainText(reason.slice(0, 24), { timeout: 120_000 })
    }
    await expect(row).not.toContainText(/导入中|排队中/, { timeout: 30_000 })
  })

  test('收尾: 删掉全部探针文档, 并确认列表里不再有 e2e-probe-', async ({ page }) => {
    test.skip(!IMPORT_REACHES_TERMINAL, SKIP_REASON)
    await openDocs(page)

    // ⚠️⚠️ 不要用 `rows.first()` 去等"这一行消失": `.first()` 是**活定位器**,
    //   删掉一行之后它会重新解析到**下一行**探针文档上, 于是
    //   `expect(row).toHaveCount(0)` 永远等不到 —— 症状是"删不掉",
    //   真因是断言绑错了对象。
    //   正确做法: 用整个集合的**总数递减**来判定, 集合定位器不做 .first(),
    //   toHaveCount 就是稳定的。
    const rows = page.getByRole('row').filter({ hasText: PROBE_PREFIX })
    for (let i = 0; i < 10; i++) {
      const before = await rows.count()
      if (before === 0) break

      await rows.first().getByTitle('删除').click()
      // ⚠️ 确认按钮的可访问名是 **"删 除"(中间有空格)**, 不是 "删除"。
      //   antd 会给**双汉字**按钮插入空格(与 identity.spec.ts 里
      //   `<Button>登录</Button>` 可访问名为 "登 录" 是同一套规则)。
      //   于是字面量写法会"找不到一个截图里明明在页面上的按钮"。
      const confirmBar = page.locator('.ant-modal-confirm-btns')
      await expect(confirmBar).toBeVisible({ timeout: 15_000 })
      await confirmBar.locator('button').filter({ hasText: /删\s*除/ }).click()

      await expect(rows, `删掉一行后探针文档数量应从 ${before} 变成 ${before - 1}`).toHaveCount(
        before - 1,
        { timeout: 30_000 },
      )
    }

    await expect(rows).toHaveCount(0, { timeout: 30_000 })
  })
})
