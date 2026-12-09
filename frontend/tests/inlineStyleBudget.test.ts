/**
 * ============================================================
 * inlineStyleBudget.test.ts — 内联样式预算 (PRD F-13-a)
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v5):
 *   "界面的样式住在**样式层**" —— 这一族的失败模式是**慢慢长回来**:
 *   今天 179 处内联样式, 明天有人加一个 `style={{ marginTop: 8 }}`,
 *   后天又来一个 —— 每一处都"只加一行", 没人觉得它在长胖,
 *   等发现时已经没人知道哪一条是"当初来不及搬"的。
 *
 * ⭐⭐ 两条口径:
 *   ① **条数**: `style={{` 的行数 ≤ 60 (PRD F-13-a 的验收线)。
 *      基线 177 (2026-11-20 批次 UX-v5 开工前实测) ⇒ 本批降到 1。
 *   ② **归属**: 剩下的每一处内联样式, 它的元素**必须带类名** ——
 *      "这段样式归哪个类管"要说得清; 一个没有类名的内联样式
 *      就是**无主样式**, 改它只能全局搜字面量。
 *
 * ⭐ 扫描用 TS 编译器 API 而不是 grep:
 *   `style={{` 的**行数**不等于**处数** —— 一个多行的样式对象只占一行,
 *   但要按"处"计数; 而 grep 也会把注释/字符串里的 `style={{` 算进去。
 *   守卫量的是"处"(真正会渲染成内联样式的 JSX 属性)。
 *
 * ⭐ 例外登记: 少数"**不是 CSS**"的属性搬不进样式层
 *   (canvas/图表库的图形属性), 逐条登记 + 写清理由。
 *   没有理由的登记 = 无效登记。
 */

import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import ts from 'typescript'

const SRC = join(__dirname, '..', 'src')

/** PRD F-13-a 的验收线。 */
const MAX_INLINE_STYLE = 60

function walk(dir: string, exts: string[], out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, exts, out)
    else if (exts.some((e) => name.endsWith(e))) out.push(p)
  }
  return out
}

/**
 * 例外登记: 内联样式**搬不进样式层**的合法理由。
 * key = `文件相对路径:行号`, value = 理由。
 *
 * ⭐⭐ 这里登记的是**例外**, 不是"放宽预算":
 *   · 上限 `MAX_INLINE_SITE = 60` **一个数字都没动** (它是 PRD F-13-a 的验收线);
 *   · 本文件 +2 行 (2026-11-20 批次 UX-v6 P2) 加的是**一条 EXCEPTIONS 登记**,
 *     即"这一处内联样式搬不进样式层, 因为 X" ⇒ 它把这一处**移出**"必须有归属类名"
 *     的要求, 而**不是**把预算调大。
 *   ⇒ 判据: 改 MAX_INLINE_SITE 会被本文件自己的断言看见; 删 EXCEPTIONS 会被
 *     "撤掉归属类名例外登记"那条用例看见 (mutation_probe 里有对应变异)。
 */
const EXCEPTIONS: Record<string, string> = {
  'components/DashboardView.tsx:333':
    'AntV Charts 的 <Line> —— stroke / lineWidth 是**图形属性**(画进 canvas/SVG), 不是 CSS; 收进样式层画不出来 (2026-12-09 批次 3b 去卡片壳后行号 326 → 333)',
  'components/DocumentManager.tsx:329':
    'antd <Dragger> 的 style prop —— antd 的 CSS-in-JS 给 `.ant-upload-wrapper .ant-upload-drag` 写了 background / border / border-radius, 悬停与拖拽态还有更高特异性的描边色 (0,4,0); **内联样式压得住它, 单类名压不住** ⇒ 搬进类名等于把 antd 的默认灰实线描边放回来 (行为变更)。可选替代: 用 `.doc-upload-dragger .ant-upload.ant-upload-drag` (0,3,0) + 显式钉住 hover 描边, 但那等于把我们钉在 antd 的内部类名上 ⇒ 本批登记豁免, 保留内联。',
}

interface Site {
  file: string
  line: number
  tag: string
  hasClass: boolean
  text: string
}

const SITES: Site[] = []

for (const abs of walk(SRC, ['.tsx'])) {
  const text = readFileSync(abs, 'utf8')
  const sf = ts.createSourceFile(abs, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const rel = relative(SRC, abs).replace(/\\/g, '/')
  const visit = (node: ts.Node) => {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const attrs = node.attributes.properties.filter((p) => ts.isJsxAttribute(p))
      const styleAttr = attrs.find((p) => p.name.getText(sf) === 'style')
      if (styleAttr) {
        const init = styleAttr.initializer
        // 只认**对象字面量**(style={{ ... }}) —— `style={someVar}` 是"引用",
        // 不是"就地声明", 它的声明在别处(多半已经是样式层的类)。
        const isLiteral =
          !!init && ts.isJsxExpression(init) && !!init.expression &&
          ts.isObjectLiteralExpression(init.expression)
        if (isLiteral) {
          const classAttr = attrs.find((p) => p.name.getText(sf) === 'className')
          SITES.push({
            file: rel,
            line: sf.getLineAndCharacterOfPosition(styleAttr.getStart(sf)).line + 1,
            tag: node.tagName.getText(sf),
            hasClass: !!classAttr,
            text: init.getText(sf).replace(/\s+/g, ' ').slice(0, 120),
          })
        }
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(sf)
}

describe('⭐⭐ 内联样式预算 (PRD F-13-a)', () => {
  it('⭐⭐ 扫描器本身有效: 它看得见内联样式站点', () => {
    expect(SITES.length, '没扫到任何内联样式 —— 扫描路径失效了(守卫会假绿)').toBeGreaterThan(0)
    expect(
      SITES.some((s) => s.file.endsWith('DashboardView.tsx')),
      'DashboardView 里的图表 style 站点没被扫到 —— 扫描器失明了',
    ).toBe(true)
  })

  it(`⭐⭐⭐ 内联 style={{ 的处数 ≤ ${MAX_INLINE_STYLE} (基线 177)`, () => {
    expect(
      SITES.length,
      `内联样式现在有 ${SITES.length} 处 (上限 ${MAX_INLINE_STYLE}, 基线 177):\n`
        + SITES.map((s) => `  ${s.file}:${s.line}  <${s.tag}>  ${s.text}`).join('\n')
        + '\n  ⇒ 静态声明搬进样式层(类), 运行时值走 CSS 变量(theme/cssVars.ts)。',
    ).toBeLessThanOrEqual(MAX_INLINE_STYLE)
  })

  it('⭐⭐⭐ 每处内联样式都有归属类名 (或已登记例外并写明理由)', () => {
    const orphans: string[] = []
    for (const s of SITES) {
      const key = `${s.file}:${s.line}`
      if (EXCEPTIONS[key]) continue
      if (s.hasClass) continue
      orphans.push(`${key}  <${s.tag}>  ${s.text}`)
    }
    expect(
      orphans,
      `这些内联样式**没有归属类名** ⇒ 改它只能全局搜字面量:\n  ${orphans.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐ 例外登记每条都要有理由 (空理由 = 无效登记)', () => {
    const empty = Object.entries(EXCEPTIONS)
      .filter(([, reason]) => !reason || reason.trim().length < 10)
      .map(([k]) => k)
    expect(empty, '这些例外没写理由').toEqual([])
  })

  it('⭐ 例外登记不许挂在已经不存在的站点上 (行号漂移 ⇒ 登记失效)', () => {
    const known = new Set(SITES.map((s) => `${s.file}:${s.line}`))
    const stale = Object.keys(EXCEPTIONS).filter((k) => !known.has(k))
    expect(
      stale,
      `这些例外登记指向的站点已经不存在了(行号漂移?):\n  ${stale.join('\n  ')}\n`
        + '  ⇒ 登记失效 = 那个站点现在没人管了。',
    ).toEqual([])
  })
})
