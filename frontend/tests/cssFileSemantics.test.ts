/**
 * ============================================================
 * cssFileSemantics.test.ts — CSS 文件与页面语义对齐 (PRD F-13-d)
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v5):
 *   "样式规则**住在对的文件里**" —— 这一族的失败模式是**找不着**:
 *   找规则的人打开 admin.css 找 `.cost-*`(成本面板), 找不到;
 *   打开 workforce.css 找 `.team-*`(团队管理), 也找不到 ——
 *   因为两边的规则**互串了**。界面照样跑, 没有人报错。
 *
 * ⭐ 为什么这不是"整理癖":
 *   `styles/views/*.css` 的划分是**按页面**分的 (chat/employees/knowledge/
 *   workforce/admin/app)。改一个页面样式的人**只会打开那个文件** ——
 *   规则住在别的文件里, 等于这条规则没有维护入口。
 *
 * 三条硬口径:
 *   ① `.brand-*` → shell.css（品牌位是外壳的东西：顶栏 + 登录页）
 *   ② `.cost-*` → workforce.css（成本面板在观测页/大盘）
 *   ③ `.team-*` → admin.css（团队管理是管理台页签）
 *   ④ **一个类名只许在一个视图文件里出现**（同名规则分在两个文件 =
 *      两处真相源, 改一处生效、另一处漂移）。
 *
 * ⭐ 扫描只认**规则头**里的类名 —— 规则体里不该有类选择器,
 *   混进来会把 "hand" 之类误判成"有个类叫 hand"。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

const STYLES = join(__dirname, '..', 'src', 'styles')
const VIEWS = join(STYLES, 'views')

const VIEW_FILES = readdirSync(VIEWS).filter((f) => f.endsWith('.css'))
const SHELL = join(STYLES, 'app-shell.css')

function stripComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/** 规则头里出现的类名 (只取 `{` 之前的部分)。 */
function classesInRuleHeads(css: string): string[] {
  const out: string[] = []
  const stripped = stripComments(css)
  const re = /([^{}]+)\{/g
  let m: RegExpExecArray | null
  while ((m = re.exec(stripped)) !== null) {
    const cls = /\.(-?[A-Za-z_][A-Za-z0-9_-]*)/g
    let c: RegExpExecArray | null
    while ((c = cls.exec(m[1])) !== null) out.push(c[1])
  }
  return out
}

/** 每个视图文件里出现的类名集合。 */
const perFile = new Map<string, Set<string>>()
for (const f of VIEW_FILES) {
  perFile.set(f, new Set(classesInRuleHeads(readFileSync(join(VIEWS, f), 'utf8'))))
}
const shellClasses = new Set(classesInRuleHeads(readFileSync(SHELL, 'utf8')))

/** 所有视图文件里出现过的类名 → 住在哪些文件。 */
const owner = new Map<string, string[]>()
for (const [file, set] of perFile) {
  for (const c of set) {
    if (!owner.has(c)) owner.set(c, [])
    owner.get(c)!.push(file)
  }
}

describe('⭐⭐ CSS 文件与页面语义对齐 (PRD F-13-d)', () => {
  it('扫描器本身有效: 它看得见规则头里的类名', () => {
    const sample = '.a-b { color: red }\n.c-d:hover { color: blue }\n@media (x) { .e-f { color: teal } }'
    expect([...new Set(classesInRuleHeads(sample))].sort()).toEqual(['a-b', 'c-d', 'e-f'])
  })

  it('⭐⭐ `.brand-*` 只在 app-shell.css (品牌位是外壳的东西)', () => {
    const inViews: string[] = []
    for (const [file, set] of perFile) {
      for (const c of set) if (c.startsWith('brand-')) inViews.push(`${file}: .${c}`)
    }
    expect(
      inViews,
      `这些 .brand-* 规则住在视图文件里 ⇒ 找品牌位样式的人会扑空:\n  ${inViews.join('\n  ')}`,
    ).toEqual([])
    expect(
      [...shellClasses].some((c) => c.startsWith('brand-')),
      'app-shell.css 里一条 .brand-* 都没有 —— 品牌位样式去哪了?',
    ).toBe(true)
  })

  it('⭐⭐ `.cost-*` 只在 workforce.css (成本面板在观测页/大盘)', () => {
    const offenders: string[] = []
    for (const [file, set] of perFile) {
      for (const c of set) {
        if (!c.startsWith('cost-')) continue
        if (file !== 'workforce.css') offenders.push(`${file}: .${c}`)
      }
    }
    expect(
      offenders,
      `这些 .cost-* 规则不在 workforce.css:\n  ${offenders.join('\n  ')}`,
    ).toEqual([])
    expect(
      [...(perFile.get('workforce.css') ?? [])].some((c) => c.startsWith('cost-')),
      'workforce.css 里一条 .cost-* 都没有 —— 成本面板样式去哪了?',
    ).toBe(true)
  })

  it('⭐⭐ `.team-*` 只在 admin.css (团队管理是管理台页签)', () => {
    const offenders: string[] = []
    for (const [file, set] of perFile) {
      for (const c of set) {
        if (!c.startsWith('team-')) continue
        if (file !== 'admin.css') offenders.push(`${file}: .${c}`)
      }
    }
    expect(
      offenders,
      `这些 .team-* 规则不在 admin.css:\n  ${offenders.join('\n  ')}`,
    ).toEqual([])
    expect(
      [...(perFile.get('admin.css') ?? [])].some((c) => c.startsWith('team-')),
      'admin.css 里一条 .team-* 都没有 —— 团队管理样式去哪了?',
    ).toBe(true)
  })

  it('⭐⭐ 一个类名只许住在一个视图文件里 (同名规则分两处 = 两处真相源)', () => {
    // ⚠️ 只查**我们自己的**类名: `ant-*` / `anticon` 是 antd 在运行时注入的,
    //   同一个 antd 类被多个视图文件"提到"是正常的 (我们在不同页面微调它)。
    //   真正要防的是"同一个**我们的**类名在两个文件里各写一条规则"。
    const dupes: string[] = []
    for (const [cls, files] of owner) {
      if (/^ant(-|$)/.test(cls)) continue
      if (files.length > 1) dupes.push(`.${cls} ⇒ ${files.join(' + ')}`)
    }
    expect(
      dupes,
      `这些类名在多个视图文件里都有规则 ⇒ 改一处生效、另一处漂移:\n  ${dupes.join('\n  ')}`,
    ).toEqual([])
  })
})
