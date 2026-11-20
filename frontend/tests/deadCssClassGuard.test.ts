/**
 * ============================================================
 * deadCssClassGuard.test.ts — 样式层不许留**死规则**
 * ============================================================
 *
 * 守的性质 (2026-10-31 批次 8-P):
 *   界面上摆着的东西是不是真的 —— 这一族里的"CSS 版本"是:
 *   **一条指向已删除组件的规则**。
 *
 * ⭐⭐ 为什么它能活这么久:
 *   CSS 匹配不到就是匹配不到 —— **不报错、不告警、不变红**。
 *   而死规则不只是冗余: 它是**误判的温床** ——
 *   一个后来人看到「这里有 .shimmer-brand 的规则」, 会以为这个类**还在用**,
 *   于是照着它继续改样式; 或者反过来, 把选择器指向它、以为生效了。
 *   (仓库里已经有这个病的**实证**: `shellClassGuard.test.ts` 守的
 *    "沉浸态藏外壳" 就是一条指向**已删除组件** `.shell-sider` 的规则,
 *    页面照常渲染、"藏外壳"根本没发生。)
 *
 * ⭐⭐ 本守卫守的是**效果**不是**机制**:
 *   "这个类名在 CSS 里有规则" —— 谁都能做到;
 *   "这个类名**真的被某个组件用上**" —— 才是"这条规则还在生效"。
 *
 * 判据:
 *   1. 扫描 `src/styles` 下所有 `.css` 里**规则头**出现的类名;
 *   2. 该类名必须能在 `src` 下的 `.ts` / `.tsx` 源码里找到
 *      (组件通过 className 把它用上);
 *   3. ⚠️ **`ant-` 前缀的类名放行** —— antd v5 是 CSS-in-JS,
 *      那些类名由运行时注入, **本来就不出现在我们的源码里**。
 *      (实测 tokens.css 里 48 个"看起来死"的类全是这一类。)
 *
 * ⭐ 剥注释: 本仓库的纪律是"凡是判断都写进注释", 于是注释里**提到**
 *   某个类名是正常写法 ⇒ 不剥注释就假红(与 shellClassGuard 同款)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const STYLES = join(SRC, 'styles')

function allFiles(dir: string, exts: string[]): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      out.push(...allFiles(full, exts))
    } else if (exts.some((e) => entry.endsWith(e))) {
      out.push(full)
    }
  }
  return out
}

const CSS_FILES = allFiles(STYLES, ['.css'])
const SOURCE_FILES = allFiles(SRC, ['.ts', '.tsx'])

/** 剥掉 CSS 注释。 */
function stripCssComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/**
 * 取出**规则头**里出现的类名。
 *
 * ⚠️ 只取 `{` **之前**的部分 —— 规则体(声明)里不该有类选择器,
 *   混进来会把手误判成"有个类叫 hand"。
 */
function classesInRuleHeads(css: string): string[] {
  const out: string[] = []
  const stripped = stripCssComments(css)
  // 逐条规则: 从选择器到第一个 `{`
  const re = /([^{}]+)\{/g
  let m: RegExpExecArray | null
  while ((m = re.exec(stripped)) !== null) {
    const head = m[1]
    // @media / @keyframes / @supports 等 at-rule 的 prelude 里也可能带选择器,
    // 一并扫 —— 里面的类名同样是"被选中的类"。
    const cls = /\.([A-Za-z_][A-Za-z0-9_-]*)/g
    let c: RegExpExecArray | null
    while ((c = cls.exec(head)) !== null) out.push(c[1])
  }
  return out
}

const SOURCE_BLOB = SOURCE_FILES.map((f) => readFileSync(f, 'utf-8')).join('\n')

/**
 * ⭐⭐ 源码里的**可拼接前缀** —— 形如 `` `office-badge-${x}` `` 里的 `office-badge-`。
 *
 * 为什么必须懂这个: 有一批类名是**运行时拼出来**的
 *   · `office-desk-row-${modifier}`  ⇒ office-desk-row-far / -mid / -near
 *   · `office-badge-${badgeSuffix}`   ⇒ office-badge-running / -pending / …
 * 它们在源码里**不会以完整形态出现** ⇒ 只查字面量会把**活的规则**判成死的
 * ⇒ 那会逼着人把活规则删掉 ⇒ 比没有守卫更糟。
 *
 * ⇒ 判据: 类名 X 活, 当且仅当
 *   ① 源码里**逐字**出现 X, 或
 *   ② X = 某个可拼接前缀 P + 某个**字面量**后缀 S
 *      (前缀来自模板字面量, 后缀来自源码里的字符串字面量 ⇒ 拼接得出来)。
 */
function composablePrefixes(blob: string): string[] {
  const out = new Set<string>()
  const re = /`([^`]*?)\$\{/g
  let m: RegExpExecArray | null
  while ((m = re.exec(blob)) !== null) {
    for (const tok of m[1].split(/\s+/)) {
      if (/[-_]$/.test(tok)) out.add(tok)
    }
  }
  return [...out]
}

/** 源码里出现过的**字符串字面量**内容(拼接后缀的候选)。 */
function stringLiterals(blob: string): Set<string> {
  const out = new Set<string>()
  const re = /'([^'\\\n]*)'|"([^"\\\n]*)"/g
  let m: RegExpExecArray | null
  while ((m = re.exec(blob)) !== null) {
    const v = m[1] ?? m[2]
    if (v) out.add(v)
  }
  return out
}

const PREFIXES = composablePrefixes(SOURCE_BLOB)
const LITERALS = stringLiterals(SOURCE_BLOB)

/** 一个类名是否**活着**(被某个组件真的用上)。 */
function classIsAlive(name: string): boolean {
  if (SOURCE_BLOB.includes(name)) return true
  for (const p of PREFIXES) {
    if (!name.startsWith(p)) continue
    const suffix = name.slice(p.length)
    if (suffix && LITERALS.has(suffix)) return true
  }
  return false
}

/**
 * antd 的类名: 运行时注入, 不该要求出现在我们的源码里。
 *
 * ⚠️ 图标的类名是 **`anticon`**(没有中间的连字符) —— 它同样是 antd 注入的,
 *   源码里只会写 `<InfoCircleOutlined />` 这种组件名, 不会出现 "anticon" 字面量。
 *   ⇒ 2026-11-20 批次 UX-v5: 规则从 `ant-` 前缀放宽到 `ant` 词头。
 */
function isAntdClass(name: string): boolean {
  return name.startsWith('ant-') || name === 'anticon'
}

describe('样式层不许留死规则 (8-P)', () => {
  it('⭐⭐ styles/**/*.css 里每个类名都必须被某个组件真的用上', () => {
    expect(CSS_FILES.length, '没扫到任何 CSS 文件 —— 扫描路径失效了(守卫会假绿)').toBeGreaterThan(0)

    const dead: string[] = []
    for (const file of CSS_FILES) {
      const css = readFileSync(file, 'utf-8')
      const classes = [...new Set(classesInRuleHeads(css))]
      for (const name of classes) {
        if (isAntdClass(name)) continue
        if (!classIsAlive(name)) {
          dead.push(`${file.replace(SRC, 'src')}: .${name}`)
        }
      }
    }

    expect(
      dead,
      `样式层有 ${dead.length} 条**死规则**: 类名在 CSS 里有规则, 但没有任何组件用上它。\n`
        + `  ⇒ 这种规则不会报错、不会告警, 只会让后来人误以为它还在生效。\n`
        + `  ⇒ 修法: 删掉这些规则(以及只服务于它们的 @keyframes / 变量)。\n`
        + `  ⇒ 若某个类是**运行时拼接**出来的, 请在源码里也写出那个字面量前缀。\n`
        + dead.join('\n'),
    ).toEqual([])
  })

  it('⭐⭐ 扫描器本身有效: 它**看得见**已知的死类名样本', () => {
    // ⭐ 自检: 判据要能报出问题 ⇒ 先证明"提取器确实能提取出类名"。
    const sample = '.a-b { color: red }\n.c-d:hover { color: blue }\n@media (x) { .e-f { color: teal } }'
    const found = [...new Set(classesInRuleHeads(sample))].sort()
    expect(found).toEqual(['a-b', 'c-d', 'e-f'])
  })

  it('⭐ 剥注释有效: 注释里提到的类名**不算**死规则', () => {
    const withComment = '/* 旧组件的 .ghost-class 已删 */\n.real-class { color: red }'
    const found = [...new Set(classesInRuleHeads(withComment))]
    expect(found).toEqual(['real-class'])
  })
})
