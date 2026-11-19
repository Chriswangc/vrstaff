/**
 * ============================================================
 * uxv4PrdItems.test.ts — PRD 条目守卫 (2026-11-19 UX-v4)
 * ============================================================
 *
 * ⭐ 本文件守 PRD F-05 (对话空态左缘对齐) / F-06 (窄抽屉表格) / F-10 (卡片网格) 三条。
 *
 * ⭐⭐ 为什么大多断言在**样式层**:
 *   jsdom 没有布局引擎 ⇒ 算不出 boundingBox / 渲染宽度 ⇒ 像素级复核
 *   交给浏览器级 (Playwright), 这里守住**结构**:
 *   "三块的左缘由同一组 CSS 决定" / "表格是固定布局且列宽有定义" /
 *   "网格的末行会撑满"。
 *
 * ⭐⭐ 反向自检: 判据本身失明时必须报错 (见每组末尾的「扫描器自检」)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const STYLES = join(SRC, 'styles')

const CHAT_CSS = readFileSync(join(STYLES, 'views', 'chat.css'), 'utf-8')
const KNOWLEDGE_CSS = readFileSync(join(STYLES, 'views', 'knowledge.css'), 'utf-8')
const EMPLOYEES_CSS = readFileSync(join(STYLES, 'views', 'employees.css'), 'utf-8')
const CHAT_WINDOW = readFileSync(join(SRC, 'components', 'ChatWindow.tsx'), 'utf-8')
const DOC_MANAGER = readFileSync(join(SRC, 'components', 'DocumentManager.tsx'), 'utf-8')
const CHIEF_HOME = readFileSync(join(SRC, 'components', 'ChiefHome.tsx'), 'utf-8')

/** 剥掉 TS 注释 —— 本仓库的纪律是"凡是判断都写进注释", 不剥会假红。 */
function stripComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
}

/**
 * 收集某个选择器的**全部**规则体 (不是只有最后一条)。
 *
 * ⭐ 为什么不能只取最后一条: 一个选择器常被写成「基线规则 + 后来的覆盖规则」
 *   两条 (比如欢迎语容器: 基线定 max-width/margin, 覆盖规则调 padding)。
 *   只取最后一条 ⇒ 判据量的是半个规则 ⇒ 假红或假绿。
 */
function allRuleBodies(css: string, selector: string): string {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const out: string[] = []
  const re = new RegExp(`${esc}\\s*[,{]`, 'g')
  let m: RegExpExecArray | null
  while ((m = re.exec(css)) !== null) {
    const at = m.index + m[0].length - 1
    const open = css[at] === '{' ? at : css.indexOf('{', at)
    if (open < 0) continue
    const close = css.indexOf('}', open)
    if (close < 0) continue
    out.push(css.slice(open + 1, close))
  }
  return out.join('\n')
}

describe('PRD F-05 · 对话空态三块的左缘对齐', () => {
  /** 三块的类名: 欢迎卡 / 推荐词组 / 输入区 */
  const BLOCKS = [
    '.chat-block-fx-2--fx-1-d-flex-ai-center-jc-fs-p-24px-maw-chat-max-width-m-0-auto-w-full',
    '.chat-box-p--p-0-24px-16px-maw-chat-max-width-m-0-auto-w-full',
    '.chat-block-fs2--fs2-0-p-12px-24px-20px-maw-chat-max-width-w-full-1u4djz',
  ]

  it('⭐⭐⭐ 三块都限宽到 --chat-max-width 且水平居中 (同一条轴的起点)', () => {
    for (const cls of BLOCKS) {
      const body = allRuleBodies(CHAT_CSS, cls)
      expect(body, `chat.css 里没有规则 ${cls}`).not.toBe('')
      expect(body, `${cls} 没有限宽到 --chat-max-width ⇒ 三块不在同一条轴上`).toMatch(
        /max-width:\s*var\(--chat-max-width\)/,
      )
      expect(body, `${cls} 没有水平居中 ⇒ 三块不在同一条轴上`).toMatch(/margin:\s*0 auto/)
    }
  })

  it('⭐⭐⭐ 三块的左内边距都是 24px (左缘 = 限宽框左缘 + 24px)', () => {
    for (const cls of BLOCKS) {
      const body = allRuleBodies(CHAT_CSS, cls)
      // 左侧内边距要么写死 24px, 要么走 var(--space-6) (= 24px)
      const left24 = /padding:\s*var\(--space-6\)\s+24px/.test(body)
      const left24b = /padding:\s*0 24px/.test(body)
      const left24c = /padding:\s*12px 24px 20px/.test(body)
      const left24d = /padding:\s*24px/.test(body)
      expect(
        left24 || left24b || left24c || left24d,
        `${cls} 的左内边距不是 24px ⇒ 三块的左缘不在同一条轴上\n规则体:\n${body}`,
      ).toBe(true)
    }
  })

  it('⭐⭐ 欢迎卡的内容**左对齐**(不居中) —— 居中就离开了那条轴', () => {
    const body = allRuleBodies(
      CHAT_CSS,
      '.chat-block-fx-2--fx-1-d-flex-ai-center-jc-fs-p-24px-maw-chat-max-width-m-0-auto-w-full',
    )
    expect(body, '欢迎卡容器没有左对齐声明').toMatch(/justify-content:\s*flex-start/)
    expect(body, '欢迎卡容器仍在水平居中 ⇒ 欢迎卡左缘离开那条轴').not.toMatch(
      /justify-content:\s*center/,
    )
  })

  it('⭐⭐ 反向自检: 规则提取器看得见已知的规则, 看不见不存在的规则', () => {
    expect(allRuleBodies(CHAT_CSS, BLOCKS[0])).not.toBe('')
    expect(allRuleBodies(CHAT_CSS, '.chat-nonexistent-class')).toBe('')
  })
})

describe('PRD F-06 · 窄抽屉(560px)里的表格不逐字折行', () => {
  it('⭐⭐⭐ 表格是**固定布局** ⇒ 列宽由列定义决定, 不被内容压扁', () => {
    const code = stripComments(DOC_MANAGER)
    expect(code, '文档表格没有 tableLayout="fixed" ⇒ 表头会被内容压成单字列').toMatch(
      /tableLayout="fixed"/,
    )
  })

  it('⭐⭐⭐ 表格收成**三列**(文件名 / 状态 / 操作) —— 其余可省略', () => {
    const code = stripComments(DOC_MANAGER)
    const titles = [...code.matchAll(/title:\s*'([^']+)'/g)].map((m) => m[1])
    // 只数**表格列**的 title (组件里还有别的 title 属性)
    const colTitles = titles.filter((t) =>
      ['文件名', '状态', '操作', '类型', '大小', '导入进度 / 结果', '导入时间'].includes(t),
    )
    expect(
      colTitles,
      `表格列的标题是 ${JSON.stringify(colTitles)} ⇒ 期望恰好三列 (文件名/状态/操作)`,
    ).toEqual(['文件名', '状态', '操作'])
  })

  it('⭐⭐⭐ 文件名列 ellipsis + 固定宽度 ⇒ 长文件名省略而不是折行', () => {
    const code = stripComments(DOC_MANAGER)
    expect(code, '文件名列没有 ellipsis ⇒ 长文件名会把行撑高').toMatch(/ellipsis:\s*true/)
    expect(code, '文件名列没有固定宽度').toMatch(/width:\s*92/)
    expect(code, '状态列没有固定宽度').toMatch(/width:\s*88/)
  })

  it('⭐⭐ 其余信息(类型/大小/失败原因)进了第二行与 title ⇒ 不是静默丢失', () => {
    const code = stripComments(DOC_MANAGER)
    expect(code, '文件名列没有第二行').toMatch(/doc-name-cell-meta/)
    expect(code, '文件名列没有 title(全文入口)').toMatch(/fullTitle/)
    expect(code, '第二行没有带上类型/大小').toMatch(/record\.type/)
    expect(code, '第二行没有带上大小').toMatch(/record\.size/)
  })

  it('⭐⭐ 样式层: 文件名单元格的省略号规则齐全', () => {
    for (const cls of ['.doc-name-cell', '.doc-name-cell-text', '.doc-name-cell-meta']) {
      const body = allRuleBodies(KNOWLEDGE_CSS, cls)
      expect(body, `knowledge.css 里没有规则 ${cls}`).not.toBe('')
    }
    expect(allRuleBodies(KNOWLEDGE_CSS, '.doc-name-cell-text')).toMatch(
      /text-overflow:\s*ellipsis/,
    )
    expect(allRuleBodies(KNOWLEDGE_CSS, '.doc-name-cell-text')).toMatch(/white-space:\s*nowrap/)
  })
})

describe('PRD F-10 · 卡片网格满宽 + 超长文本不丢信息', () => {
  it('⭐⭐⭐ 数据驱动的两块网格改成换行 + 基准宽按 --card-cols ⇒ 末行撑满', () => {
    const body = allRuleBodies(EMPLOYEES_CSS, '.chief-row--d-flex-fw-wrap-g-space-3')
    expect(body, 'employees.css 里没有「常见问题」网格的换行规则').not.toBe('')
    expect(body, '网格必须换行(末行才能撑满)').toMatch(/flex-wrap:\s*wrap;/)

    const item = allRuleBodies(EMPLOYEES_CSS, '.chief-row-item--fb-1-1-card-cols')
    expect(item, 'employees.css 里没有每张卡的基准宽规则').not.toBe('')
    expect(item, '基准宽没走 --card-cols ⇒ 列数口径散成两处').toMatch(
      /flex:\s*1 1 calc\(\(100% - \(var\(--card-cols\) - 1\)/,
    )
  })

  it('⭐⭐⭐ 主管页的网格用上了新的换行类与基准宽类', () => {
    const code = stripComments(CHIEF_HOME)
    expect(code, 'ChiefHome 里没用换行网格类').toMatch(/chief-row--d-flex-fw-wrap-g-space-3/)
    expect(code, 'ChiefHome 里没用换行网格类').toMatch(/chief-row-gtc--d-flex-fw-wrap-g-space-3/)
    expect(code, 'ChiefHome 里没用每张卡的基准宽类').toMatch(/chief-row-item--fb-1-1-card-cols/)
    // 旧的定死列数类不许再出现 (类名与样式同批改)
    expect(code, 'ChiefHome 里还留着旧的定死列数类名').not.toMatch(
      /chief-row(-gtc)?--d-grid-gtc-repeat-card-cols/,
    )
  })

  it('⭐⭐⭐ 被 ellipsis 截断的副标题必须有全文入口 (title + aria-label)', () => {
    const code = stripComments(CHIEF_HOME)
    const truncated = /chief-row-fs-2--fs-xs-c-muted-ws-nowrap-ov-hidden-tov-ellipsis/.exec(code)
    expect(truncated, '找不到主管页团队卡的副标题').toBeTruthy()
    // 副标题那一段里必须同时有 title 与 aria-label
    const around = code.slice(Math.max(0, truncated!.index - 400), truncated!.index + 400)
    expect(around, '副标题没有 title ⇒ 截断后末尾信息丢失').toMatch(/title=/)
    expect(around, '副标题没有 aria-label ⇒ 读屏也拿不到全文').toMatch(/aria-label=/)
  })
})
