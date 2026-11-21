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
import { cssRuleBody } from './helpers/cssRule'

const SRC = join(__dirname, '..', 'src')
const STYLES = join(SRC, 'styles')

const CHAT_CSS = readFileSync(join(STYLES, 'views', 'chat.css'), 'utf-8')
const KNOWLEDGE_CSS = readFileSync(join(STYLES, 'views', 'knowledge.css'), 'utf-8')
const EMPLOYEES_CSS = readFileSync(join(STYLES, 'views', 'employees.css'), 'utf-8')
const TOKENS_CSS = readFileSync(join(STYLES, 'tokens.css'), 'utf-8')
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

/**
 * 取一条规则体的**左内边距** (padding 简写的左值)。
 *
 * ⭐ CSS padding 简写的四值语义: 1 值 = 四边 / 2 值 = 上下·左右 /
 *   3 值 = 上·左右·下 / 4 值 = 上·右·下·左。
 * @returns 左内边距的原始文本 (如 '24px' / 'var(--space-6)'); 没有则 null
 */
function leftPaddingOf(body: string): string | null {
  const explicit = /padding-left\s*:\s*([^;]+);/.exec(body)
  if (explicit) return explicit[1].trim()
  const m = /padding\s*:\s*([^;]+);/.exec(body)
  if (!m) return null
  const parts = m[1].trim().split(/\s+/)
  if (parts.length === 1) return parts[0]
  if (parts.length === 2 || parts.length === 3) return parts[1]
  return parts[3]
}

describe('PRD F-05 · 对话空态三块的左缘对齐', () => {
  /** 三块的类名: 欢迎卡 / 推荐词组 / 输入区 */
  const BLOCKS = [
    '.chat-empty-welcome',
    '.chat-box-p--p-0-24px-16px-maw-chat-max-width-m-0-auto-w-full',
    '.chat-composer',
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
      // ⭐⭐ 2026-11-21 (批次 UX-v6 间距归位): 这条断言原来枚举的是
      //   **整条 padding 简写的字面量** (`padding: 12px 24px 20px` …) ——
      //   那是"把当时的值抄下来", 不是"左内边距是 24px"这条性质:
      //   纵向那档一归位 (20px → 16px), 整条简写就变了 ⇒ 断言红了,
      //   而被它守的性质 (三块左缘同轴) **一个字都没坏**。
      //   ⇒ 改成**按语义取左内边距**: 解析 padding 简写的左值 (1/2/3/4 值都算),
      //     再判它是不是 24px (写死或走 var(--space-6) 都算)。
      //   ⚠️ 只取**顶层**规则 (cssRuleBody 不含 @media 块): 窄屏档故意把左内边距
      //     收到 16px / 12px —— 那是窄屏布局的有意收紧, 不是"左缘错位"。
      const left = leftPaddingOf(cssRuleBody(CHAT_CSS, cls))
      expect(
        left === '24px' || left === 'var(--space-6)',
        `${cls} 的左内边距不是 24px (实际 ${left ?? '没有 padding 声明'}) `
          + `⇒ 三块的左缘不在同一条轴上\n规则体:\n${body}`,
      ).toBe(true)
    }
  })

  it('⭐⭐ 欢迎卡的内容**左对齐**(不居中) —— 居中就离开了那条轴', () => {
    const body = allRuleBodies(
      CHAT_CSS,
      '.chat-empty-welcome',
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

  it('⭐⭐⭐ 表头行高 ≤ 32px (F-06-c 的截图基线): 表头必须压紧', () => {
    // ⭐⭐ 2026-11-21 欠账修复: 浏览器级实测 (e2e/uxv4Layout.spec.ts F-06-a)
    //   表头行高 **39px** = 行盒 22px (antd 默认 14px × 1.5714) + 上下内边距 8px×2
    //   + 1px 边框 ⇒ 破了 F-06-c 的 ≤ 32px 基线 (断言 39 > 32 ⇒ 红)。
    // ⇒ 表头改成: 字号 --text-table (12px) + 行高 --leading-body (1.5)
    //   + 上下内边距 --space-1 (4px) ⇒ 18+8+1 = **27px** ✓。
    // ⚠️ 这条只守**样式层**: 真像素仍由浏览器级 e2e 量 (jsdom 没有布局引擎)。
    const body = allRuleBodies(KNOWLEDGE_CSS, '.doc-page .ant-table-thead > tr > th')
    expect(body, 'knowledge.css 里没有「文档表格表头压紧」的规则 ⇒ 表头仍是 39px').not.toBe('')
    expect(body, '表头字号没走 --text-table (12px) ⇒ 行高压不下来').toMatch(
      /font-size:\s*var\(--text-table\)/,
    )
    expect(body, '表头行高没走 --leading-body ⇒ 「表头占几行」的判定会飘').toMatch(
      /line-height:\s*var\(--leading-body\)/,
    )
    expect(body, '表头上下内边距没收 ⇒ 行高仍超 32px').toMatch(
      /padding-block:\s*var\(--space-1\)/,
    )
  })

  it('⭐⭐⭐ 表头行高 ≤ 32px 与「占行数 ≤ 1」是**算出来的**, 不是抄来的', () => {
    // ⭐⭐ 2026-11-21 (技术总监裁定): 必须有一条守卫把 **32px 这条基线本身**钉住 ——
    //   上一条只验「字号 / 行高 / 内边距三样声明在不在」, 有人把 var(--space-1) 改成
    //   var(--space-2) 它照样绿, 而表头会从 27px 涨到 35px ⇒ 判据失明。
    // ⇒ 这里**从样式层的实际取值把行高算出来** (规则里的值先解析成 var 引用,
    //   再查 tokens.css 的刻度) ⇒ 改规则或改 token 都会立刻红。
    //   · 行盒 = 字号 × 行高 (12 × 1.5 = 18)
    //   · 表头行高 = 行盒 + 上下内边距 (4×2) + antd 的 1px 边框 = **27px**
    //   · 「表头占几行」= 内容高 ÷ 行高; e2e 的判定是 Math.round(...) ≤ 1
    const body = allRuleBodies(KNOWLEDGE_CSS, '.doc-page .ant-table-thead > tr > th')
    const token = (name: string): string => {
      const m = TOKENS_CSS.match(new RegExp(`--${name}:\\s*([^;]+);`))
      if (!m) throw new Error(`tokens.css 没有 --${name}`)
      return m[1].trim()
    }
    const declared = (prop: string): string => {
      const m = body.match(new RegExp(`${prop}\\s*:\\s*([^;]+);`))
      if (!m) throw new Error(`表头规则里没有 ${prop} 声明`)
      return m[1].trim().replace(/!important/g, '').trim()
    }
    /** 把 var(--x) 换成 token 的字面值, 再取数字。 */
    const resolve = (raw: string): number => {
      const v = raw.replace(/var\((--[a-z0-9-]+)\)/gi, (_all, name: string) => token(name.replace(/^--/, '')))
      const n = parseFloat(v)
      return Number.isFinite(n) ? n : 0
    }
    const fontSize = resolve(declared('font-size'))
    const lineHeightRatio = resolve(declared('line-height'))
    const padBlock = resolve(declared('padding-block'))
    const lineBox = fontSize * lineHeightRatio
    const rowHeight = lineBox + padBlock * 2 + 1

    expect(
      rowHeight,
      `表头行高算出来是 ${rowHeight}px (字号 ${fontSize} × 行高 ${lineHeightRatio} `
        + `+ 内边距 ${padBlock}×2 + 1px 边框) ⇒ 破了 F-06-c 的 32px 基线`,
    ).toBeLessThanOrEqual(32)
    const lines = Math.round((lineBox + padBlock * 2) / lineBox)
    expect(
      lines,
      `表头内容高 ${lineBox + padBlock * 2}px ÷ 行高 ${lineBox}px ≈ ${lines} 行 `
        + '⇒ 会折成「单字独占一行」',
    ).toBeLessThanOrEqual(1)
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
    const body = allRuleBodies(EMPLOYEES_CSS, '.employees-chief-row')
    expect(body, 'employees.css 里没有「常见问题」网格的换行规则').not.toBe('')
    expect(body, '网格必须换行(末行才能撑满)').toMatch(/flex-wrap:\s*wrap;/)

    const item = allRuleBodies(EMPLOYEES_CSS, '.employees-card-cell')
    expect(item, 'employees.css 里没有每张卡的基准宽规则').not.toBe('')
    expect(item, '基准宽没走 --card-cols ⇒ 列数口径散成两处').toMatch(
      /flex:\s*1 1 calc\(\(100% - \(var\(--card-cols\) - 1\)/,
    )
  })

  it('⭐⭐⭐ 主管页的网格用上了新的换行类与基准宽类', () => {
    const code = stripComments(CHIEF_HOME)
    expect(code, 'ChiefHome 里没用换行网格类').toMatch(/employees-chief-row/)
    expect(code, 'ChiefHome 里没用换行网格类').toMatch(/employees-chief-grid-row/)
    expect(code, 'ChiefHome 里没用每张卡的基准宽类').toMatch(/employees-card-cell/)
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
