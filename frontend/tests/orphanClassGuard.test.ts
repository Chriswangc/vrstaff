/**
 * ============================================================
 * orphanClassGuard.test.ts — 源码里的类名不许"有类名无规则"
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v5 · PRD F-13-c):
 *   "这个类名到底管什么样式" —— 这一族的失败模式是**说不清**:
 *   组件上写着 `className="dag-legend-sample"`, 样式层里**没有这条规则**,
 *   于是这个类名什么也没做。界面照样跑, 没有报错 ——
 *   后来人以为"它有样式"(所以不敢删), 或者反过来以为"它没样式"(于是加了
 *   一份**重复**的规则)。两种猜法都会让样式层慢慢长歪。
 *
 * ⭐ 它和 deadCssClassGuard 是**镜像**:
 *   deadCssClassGuard: CSS 里有规则, 但没人用 ⇒ 死规则;
 *   本守卫:           源码里用了, 但 CSS 里没规则 ⇒ 死类名。
 *   两边合起来才是"类名与规则一一对应"。
 *
 * ⭐ 三种**合法**的"没有规则"(判据必须认出来, 否则会假红):
 *   ① codemod 的命名空间锚点: `chat-block` 本身没有规则, 但
 *      `chat-block--d-flex-…` 有 ⇒ 前者是后者的**前缀**。
 *   ② 运行时拼出来的类名: `office-desk-row-${modifier}` ⇒ 前缀
 *      `office-desk-row-` + 字面量后缀, 拼出来的那几个有规则。
 *   ③ 豁免登记: 明确写下"为什么它不需要规则"(每条都要有理由)。
 *
 * ⭐ 扫描用 TS 编译器 API 而不是正则 —— className 的写法太杂
 *   (字符串 / 模板 / 表达式 / 三元), 正则会把 `cond ? 'a' : 'b'` 里的
 *   片段切出来当类名。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import ts from 'typescript'

const SRC = join(__dirname, '..', 'src')

function walk(dir: string, exts: string[], out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, exts, out)
    else if (exts.some((e) => name.endsWith(e))) out.push(p)
  }
  return out
}

const rel = (f: string) => relative(SRC, f).replace(/\\/g, '/')

const CSS_FILES = walk(SRC, ['.css'])
const TS_FILES = walk(SRC, ['.ts', '.tsx'])

function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

/** CSS 规则头里出现的类名。 */
function cssClassNames(): Set<string> {
  const out = new Set<string>()
  for (const f of CSS_FILES) {
    const css = stripComments(readFileSync(f, 'utf8'))
    const re = /([^{}]+)\{/g
    let m: RegExpExecArray | null
    while ((m = re.exec(css)) !== null) {
      const cls = /\.(-?[A-Za-z_][A-Za-z0-9_-]*)/g
      let c: RegExpExecArray | null
      while ((c = cls.exec(m[1])) !== null) out.add(c[1])
    }
  }
  return out
}

const CSS_CLASSES = cssClassNames()

/** CSS 里所有以某个前缀开头的类名 (用于锚点/运行时拼接判定)。 */
function cssClassesStartingWith(prefix: string): boolean {
  for (const c of CSS_CLASSES) if (c.startsWith(prefix)) return true
  return false
}

interface SourceClass {
  /** 使用它的文件 (相对 src/)。 */
  files: Set<string>
  /** 它是不是模板字面量里"可拼接前缀"的尾巴 (如 `office-desk-row-`)。 */
  composable: boolean
}

const SOURCE_CLASSES = new Map<string, SourceClass>()

/** 源码里的字符串字面量 (运行时拼接的后缀候选)。 */
const STRING_LITERALS = new Set<string>()

function bump(name: string, file: string) {
  if (!SOURCE_CLASSES.has(name)) SOURCE_CLASSES.set(name, { files: new Set(), composable: false })
  SOURCE_CLASSES.get(name)!.files.add(file)
}

for (const abs of TS_FILES) {
  const text = readFileSync(abs, 'utf8')
  const sf = ts.createSourceFile(abs, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const file = rel(abs)

  // 字符串字面量 (拼接后缀候选)
  const visitStrings = (node: ts.Node) => {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      STRING_LITERALS.add(node.text)
    } else if (ts.isTemplateExpression(node)) {
      STRING_LITERALS.add(node.head.text)
    }
    ts.forEachChild(node, visitStrings)
  }
  visitStrings(sf)

  const visit = (node: ts.Node) => {
    if (ts.isJsxAttribute(node) && node.name.getText(sf) === 'className') {
      const collect = (n: ts.Node | undefined, out: string[]) => {
        if (!n) return
        if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) {
          out.push(n.text)
        } else if (ts.isTemplateExpression(n)) {
          out.push(n.head.text)
          // 模板里的 `${}` 之前的部分是**可拼接前缀**
          for (const tok of n.head.text.split(/\s+/)) {
            if (/[-_]$/.test(tok)) {
              if (!SOURCE_CLASSES.has(tok)) SOURCE_CLASSES.set(tok, { files: new Set(), composable: true })
              SOURCE_CLASSES.get(tok)!.files.add(file)
              SOURCE_CLASSES.get(tok)!.composable = true
            }
          }
        } else if (ts.isJsxExpression(n)) {
          collect(n.expression, out)
        } else if (ts.isConditionalExpression(n)) {
          // ⚠️ 只取两个分支 —— **不能**顺着条件往下走:
          //   `status === 'busy' ? 'a' : undefined` 里的 'busy' 是**状态值**,
          //   不是类名 (早期版本顺着走, 把 busy/back/failed 判成孤儿类名)。
          collect(n.whenTrue, out)
          collect(n.whenFalse, out)
        } else if (ts.isParenthesizedExpression(n)) {
          collect(n.expression, out)
        } else if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.PlusToken) {
          collect(n.left, out)
          collect(n.right, out)
        } else if (ts.isArrayLiteralExpression(n)) {
          for (const el of n.elements) collect(el, out)
        }
        // 其余形态(一元/调用/对象…)不收集 —— 那里的字符串不是类名。
      }
      const lits: string[] = []
      collect(node.initializer, lits)
      for (const lit of lits) {
        for (const tok of lit.split(/\s+/)) {
          if (!/^-?[a-z][A-Za-z0-9_-]*$/.test(tok)) continue
          bump(tok, file)
        }
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(sf)
}

/**
 * 豁免登记: 类名在源码里用着, 但**故意没有** CSS 规则。
 * 每条必须写清理由 —— 没有理由的登记等于没有登记。
 */
const EXEMPT: Record<string, string> = {}

/** 一个类名是不是"有规则 / 合法的无规则"。 */
function explained(name: string): boolean {
  if (CSS_CLASSES.has(name)) return true
  if (EXEMPT[name]) return true
  // ① codemod 命名空间锚点: `x` 与 `x--…` 成对
  if (cssClassesStartingWith(`${name}--`)) return true
  // ② 运行时拼接: `office-desk-row-` + 字面量后缀
  const info = SOURCE_CLASSES.get(name)
  if (info?.composable) {
    for (const lit of STRING_LITERALS) {
      if (lit && CSS_CLASSES.has(name + lit)) return true
    }
    // 前缀本身在 CSS 里能拼出规则 ⇒ 也算数
    if (cssClassesStartingWith(name)) return true
  }
  return false
}

describe('⭐⭐ 源码里的类名不许"有类名无规则" (PRD F-13-c)', () => {
  it('扫描器本身有效: 它看得见 className 里的类名, 也认得 CSS 规则', () => {
    expect(SOURCE_CLASSES.size, '没扫到任何 className —— 扫描路径失效了(守卫会假绿)').toBeGreaterThan(50)
    expect(CSS_CLASSES.size).toBeGreaterThan(50)
    expect(CSS_CLASSES.has('office-desk-art')).toBe(true)
  })

  it('⭐⭐ 每个类名都有规则 (或已登记豁免)', () => {
    const orphans: string[] = []
    for (const [name, info] of SOURCE_CLASSES) {
      if (explained(name)) continue
      orphans.push(`.${name}  ← ${[...info.files].join(', ')}`)
    }
    expect(
      orphans,
      `源码里有 ${orphans.length} 个**有类名无规则**的类名:\n`
        + `  ⇒ 这个类名什么也没做 —— 但后来人以为它有样式(或以为它没有)。\n`
        + `  ⇒ 修法二选一: ① 补一条真规则; ② 删掉这个类名。\n`
        + orphans.join('\n  '),
    ).toEqual([])
  })

  it('⭐ 豁免登记每条都要有理由 (空理由 = 无效登记)', () => {
    const empty = Object.entries(EXEMPT)
      .filter(([, reason]) => !reason || reason.trim().length < 8)
      .map(([name]) => name)
    expect(empty, '这些豁免没写理由').toEqual([])
  })

  it('⭐ 本批点名的 6 个类名已逐条处置 (不再是有类名无规则)', () => {
    // 补规则的 6 个（module-switch-label: ModuleSwitch 随双模块切换恢复，
    // 规则在 shell.css 的 .module-switch-label）
    const fixed = [
      'workforce-obs-funnel-column',
      'admin-user-menu-role-hint',
      'office-desk-skeleton',
      'office-chair',
      'office-mug',
      'module-switch-label',
    ]
    const still = fixed.filter((n) => !explained(n))
    expect(still, '这些类名还没被处置').toEqual([])
    // 删类名的 3 个 (office-desk-art-empty 已从组件里删掉;
    //   dag-legend-sample / workforce-dag-fit-button 随 DAG 编排画布整块删除而消失)
    for (const gone of [
      'office-desk-art-empty',
      'dag-legend-sample',
      'workforce-dag-fit-button',
    ]) {
      expect(
        SOURCE_CLASSES.has(gone),
        `${gone} 已删类名(不该再出现在组件里)`,
      ).toBe(false)
    }
  })
})
