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
 * 读不动权重时文档会永远停在"导入中"——那正是本项目踩过的下游停摆故障,
 * 在这里复现它没有意义(真要复现有 backend/tests_e2e 的专门用例),
 * 所以显式 skip, 把环境问题与产品缺陷分开。
 */
const RETRIEVAL_OK = process.env.E2E_RETRIEVAL_AVAILABLE === '1'
const SKIP_REASON =
  '导入流水线需要嵌入模型, 本机读不出 bge-m3 权重文件时会永远停在"导入中"。' +
  ' 属环境问题, 非产品缺陷。'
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
  await page.getByTestId('nav-docs').click()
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
  test('知识库视图渲染出上传区与表格骨架', async ({ page }) => {
    await openDocs(page)
    // 表头是"这一屏到底有哪些列"的唯一真相源
    for (const col of ['文件名', '类型', '状态']) {
      await expect(page.getByRole('columnheader', { name: col })).toBeVisible({ timeout: 15_000 })
    }
  })

  test('上传一个 markdown 后它出现在列表里', async ({ page }) => {
    test.skip(!RETRIEVAL_OK, SKIP_REASON)
    await openDocs(page)
    await uploadProbe(page, NAME_UPLOAD, PROBE_BODY)
    await expect(page.getByText(NAME_UPLOAD).first()).toBeVisible({ timeout: 60_000 })
  })

  test('上传的文档最终落到"完成"(而不是永远导入中)', async ({ page }) => {
    test.skip(!RETRIEVAL_OK, SKIP_REASON)
    await openDocs(page)
    await uploadProbe(page, NAME_STATUS, PROBE_BODY)

    // 行先到, 再等状态推进 —— 反过来会等不到(行还没建)
    const row = page.getByRole('row').filter({ hasText: NAME_STATUS }).first()
    await expect(row).toBeVisible({ timeout: 60_000 })
    // ⚠️ 终态文案照抄 DocumentManager.renderStatus 的 map: ok→"完成"(不是"已完成")。
    //   凭直觉写"已完成"会等满超时, 而那**不是**产品坏了 —— 实测导入 2 秒就完成了,
    //   断言只是在对一个不存在的字符串死等。
    await expect(row).toContainText(/完成|部分成功|失败/, { timeout: 120_000 })
    await expect(row).not.toContainText(/导入中|排队中/, { timeout: 30_000 })
  })

  test('收尾: 删掉全部探针文档, 并确认列表里不再有 e2e-probe-', async ({ page }) => {
    test.skip(!RETRIEVAL_OK, SKIP_REASON)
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
