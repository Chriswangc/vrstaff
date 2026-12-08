/**
 * ============================================================
 * workforce.spec.ts — 任务台与审批中心（浏览器级）
 * ============================================================
 *
 * 覆盖的是"员工是一等对象"这条主线在浏览器上的可见行为:
 *   建任务 → 派给某个员工 → 任务出现在任务台 → 点开能看到动作账本
 *   → 审批中心在没有待办时给出明确空态(而不是白屏或一行 undefined)。
 *
 * ⚠️ 为什么"空态"也要有用例:
 *   空态是唯一在"什么都还没发生"时就能验的东西, 而它恰恰最容易坏 ——
 *   列表接口 500 时, antd Table 会渲染成空表格而不是报错, 用户看到的是
 *   "这里什么都没有", 于是把"接口挂了"误读成"我还没建任务"。
 *   本项目已经因为空库时 dashboard/stats 返回 500 而在 lifespan 里补过
 *   建表(见 main.py 的 _ensure_documents_table), 同类问题值得盯住。
 */

import { test, expect, type Page, type Locator } from '@playwright/test'
import { AUTH_STATE_PATH } from './authState'
import { gotoView } from './nav'
import { apiGet } from './api'

test.use({ storageState: AUTH_STATE_PATH })

test.describe.configure({ timeout: 120_000 })

const TASK_TITLE = 'E2E 探针任务：请核对本月差旅报销口径'

async function openTasks(page: Page): Promise<void> {
  await page.goto('/')
  await gotoView(page, 'tasks')
  await expect(page.getByRole('tab', { name: /^任务台/ })).toBeVisible({ timeout: 20_000 })
}

/**
 * ⭐ 选 antd Select 的正确姿势 (四种错法都实测踩过)。
 *
 * 1. `getByPlaceholder('选择受理员工')` 永远选不中 —— placeholder 是 span 不是
 *    input 属性, 页面上明明写着"选择受理员工"。
 * 2. `getByRole('combobox')` 能选中那个 input, 但收起态**尺寸为 0** → 判 hidden。
 * 3. `getByRole('option')` 会命中 rc-select 留在 DOM 里的**旧下拉**(关闭时列表
 *    仍挂载, 只是父容器 display:none): 元素找得到、aria-label 还对, 永远 hidden。
 * 4. ⚠️ 即使限定在**可见的那个下拉**里, 选项仍可能是 hidden: rc-virtual-list
 *    在入场动效期间还没测量高度, 选项元素的 bounding box 是 0。
 *    下拉容器可见 ≠ 选项可见 —— 这两个断言必须分开看, 否则会得出错误结论。
 *
 * 所以最终走**键盘**: 点开选择器后 rc-select 会把焦点给搜索框,
 * ArrowDown + Enter 就是"选中一项"的原生路径, 完全绕开虚拟列表的测量与动效。
 * 这是 rc-select 官方支持的交互, 不是绕过。
 *
 * ⚠️⚠️ 但注意**选到的是哪一项**: 下拉打开时 rc-select 已经把高亮放在
 *   **第一项**上, 再按一次 ArrowDown 会把高亮推到**第二项** ——
 *   实测 ArrowDown+Enter 选出来的是「HR 助理」(名册按 employee_id 排序,
 *   第二项是 hr_assistant), 不是第一项的「财务专员」。
 *   所以"想选第一项"就**直接按 Enter**, 别多按 ArrowDown。
 *   (本文件这里只要求"随便选一个员工", 所以选中第二项也无妨;
 *    但 taskflow.spec.ts 要精确选财务专员, 那里必须直接 Enter。)
 */
async function pickSelect(page: Page, dialog: Locator, expectLabel?: RegExp): Promise<void> {
  const selector = dialog.locator('.ant-select-selector').first()
  await expect(selector).toBeVisible({ timeout: 15_000 })
  await selector.click()

  // ⭐ 直接 Enter: 下拉打开时 rc-select 已把高亮放在**第一项**(财务专员)。
  //   多按 ArrowDown 会选中第二项 —— 名册只有 6 岗时第二项是 HR 助理
  //   (旧断言正则碰巧包容它), 2026-10-26 加了虚拟前台后第二项变成
  //   「虚拟前台」, 正则不含它 → 用例红。别让断言依赖名册顺序。
  await page.keyboard.press('Enter')

  // 选中的标志是选择器里出现了标签文本, 而不是"下拉关闭了"
  if (expectLabel) {
    await expect(selector).toContainText(expectLabel, { timeout: 10_000 })
  }
}

/** 走"新建任务"弹窗建一条任务。 */
async function createTask(page: Page, title: string): Promise<void> {
  await page.getByRole('button', { name: '新建任务' }).click()
  const modal = page.getByRole('dialog')
  await expect(modal).toBeVisible({ timeout: 15_000 })

  await page.getByPlaceholder('例如: 提交 8 月差旅报销').fill(title)
  await pickSelect(page, modal, /HR 助理|IT 服务台|技术支持|人事行政/)

  await page.getByPlaceholder('做完什么算完成').fill('列出报销口径并核对')
  await page.getByPlaceholder('可断言的完成条件').fill('输出口径条目且无报错')

  await modal.getByRole('button', { name: '确 定' }).click()
}

test.describe('任务台（浏览器级）', () => {
  test('任务台渲染出表头与新建入口', async ({ page }) => {
    await openTasks(page)
    await expect(page.getByRole('button', { name: '新建任务' })).toBeVisible()
    for (const col of ['任务', '受理员工', '状态']) {
      await expect(page.getByRole('columnheader', { name: col })).toBeVisible({ timeout: 15_000 })
    }
  })

  test('新建任务缺必填项时留在弹窗里并给出校验提示', async ({ page }) => {
    await openTasks(page)
    await page.getByRole('button', { name: '新建任务' }).click()
    const modal = page.getByRole('dialog')
    await expect(modal).toBeVisible({ timeout: 15_000 })

    // 空表单直接确定: 必须被拦下
    await modal.getByRole('button', { name: '确 定' }).click()

    // 弹窗没关 = 校验拦住了; 且必须有可见的报错文案, 否则用户不知道要填什么
    await expect(modal).toBeVisible()
    await expect(page.locator('.ant-form-item-explain-error').first()).toBeVisible({ timeout: 10_000 })
  })

  test('新建任务后它出现在任务台列表里', async ({ page }) => {
    await openTasks(page)
    await createTask(page, TASK_TITLE)
    await expect(page.getByText(TASK_TITLE).first()).toBeVisible({ timeout: 30_000 })
  })

  test('点开任务能看到它的动作账本', async ({ page }) => {
    await openTasks(page)
    // ⚠️ 自己建一条, 不复用上一条用例留下的数据: 用例之间一旦有隐式依赖,
    //   上游那条失败时, 这里会报"找不到任务" —— 一个失败伪装成两个失败。
    const own = `${TASK_TITLE}（账本）`
    await createTask(page, own)

    await page.getByText(own).first().click()

    // ⚠️ 断言的是**空态**而不是账本表头: 刚创建的任务还没被运行过, 没有任何动作,
    //   组件渲染的是 Empty("该任务尚未执行任何动作")。去查"工具/风险"表头
    //   等于要求一个还没执行的任务已经有动作 —— 那是把产品行为当 bug 报。
    //   顺带确认选中真的生效: 详情里能看到我们填的验收标准。
    await expect(page.getByText('该任务尚未执行任何动作')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByText('输出口径条目且无报错')).toBeVisible({ timeout: 10_000 })
  })
})

test.describe('审批中心（浏览器级）', () => {
  test('没有待审批时给出明确空态', async ({ page, request }) => {
    // ⭐⭐ 先确认**前置条件**真的成立: 当前没有任何待审批的动作。
    //   空态断言是**全局**的 —— 一旦别的文件(比如 approvals.spec.ts)中途
    //   失败留下一条待办, 这里就会红, 而症状是"审批中心的空态坏了",
    //   真因却在另一个文件里 —— 一个失败伪装成两个失败。
    //   ⇒ 前置条件不成立就**明说**并跳过, 不猜、不硬红。
    const pending = await apiGet<{ approvals: unknown[]; total: number }>(
      request,
      '/api/approvals?status_filter=pending',
    )
    test.skip(
      pending.total > 0,
      `当前有 ${pending.total} 条待审批动作, 空态不适用(是别的用例留下的)`,
    )

    await page.goto('/')
    await gotoView(page, 'approvals')
    await expect(page.getByRole('tab', { name: /审批中心/ })).toBeVisible({ timeout: 20_000 })
    // 组件里写死的是这句空态文案(WorkforceView.tsx)
    await expect(page.getByText('当前没有待审批的动作')).toBeVisible({ timeout: 20_000 })
  })
})
