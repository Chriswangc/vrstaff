/**
 * ============================================================
 * deadTokenGuard.test.ts — 样式层不许留**死 token**
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v5 · PRD F-13-b):
 *   "tokens.css 里声明了、但全仓没有任何人用的 token" —— 这一族的
 *   失败模式是**静默的**: 死 token 不报错、不告警、不变红, 只是
 *   让 tokens.css 越滚越大, 并让人以为"这个颜色有地方在用"。
 *
 * ⭐ 为什么它和 "禁裸 hex" 那种守卫不一样:
 *   禁值守卫守的是"**值**不许出现在某处";
 *   本守卫守的是"**声明**有没有落到地上"。
 *
 * ⭐⭐ 判据必须把**三条引用通道**都算上, 少一条就会把活 token 判死:
 *   ① CSS 侧: `var(--name)` —— 最常见的通道;
 *   ② TS 侧: `tokens.<camelName>` —— 生成物 tokens.gen.ts 的投影
 *      (antdTheme / employeesTokens 消费);
 *   ③ TS 侧: 字符串字面量 `'--name'` —— canvas 消费方走
 *      `cssToken('--node-feature-accent', …)`, 它是**按名字**读 token 的,
 *      不是按 camelCase 键 ⇒ 只查 ①② 会把 7 个节点色判成死的。
 *
 * ⭐ 注释里的 token 名**不算引用** —— 本仓库的纪律是"凡是判断都写进注释",
 *   于是 tokens.css 的注释里出现 `--office-board-bg`(说明它已被删)是正常写法。
 *
 * ⭐ 生成物 tokens.gen.ts **不计入** ② —— 它是 tokens.css 的投影,
 *   拿它当引用会让每个 token 都"有引用" ⇒ 守卫恒绿(假绿)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const TOKENS_CSS = join(SRC, 'styles', 'tokens.css')
/** 生成物: 它是投影, 不算引用来源。 */
const GENERATED = 'theme/tokens.gen.ts'

function walk(dir: string, exts: string[], out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, exts, out)
    else if (exts.some((e) => name.endsWith(e))) out.push(p)
  }
  return out
}

/** 剥注释 —— 注释里的 token 名不是引用。 */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

const CSS_FILES = walk(SRC, ['.css'])
const TS_FILES = walk(SRC, ['.ts', '.tsx']).filter((f) => relative(SRC, f).replace(/\\/g, '/') !== GENERATED)

const CSS_BLOB = CSS_FILES.map((f) => stripComments(readFileSync(f, 'utf8'))).join('\n')
const TS_BLOB = TS_FILES.map((f) => stripComments(readFileSync(f, 'utf8'))).join('\n')

const ROOT_BLOCK = (() => {
  const m = stripComments(readFileSync(TOKENS_CSS, 'utf8')).match(/:root\s*\{([^{}]*)\}/)
  if (!m) throw new Error('tokens.css 没有 :root 块')
  return m[1]
})()

/** :root 里声明的 token 名 (带 --)。 */
const TOKEN_NAMES: string[] = [...ROOT_BLOCK.matchAll(/--([a-zA-Z0-9-]+)\s*:/g)].map((m) => `--${m[1]}`)

/** --foo-bar → fooBar (与 gen-tokens.mjs 的 camelCase 一致)。 */
function camelCase(name: string): string {
  return name.replace(/^--/, '').replace(/-([a-zA-Z0-9])/g, (_, c) => c.toUpperCase())
}

/**
 * 一个 token 有没有被引用。
 * @returns 引用它的文件 (相对 src/ 的路径); 空数组 = 死 token。
 */
export function referencesOf(token: string): string[] {
  const varRe = new RegExp(`var\\(\\s*${token}\\s*[,)]`)
  const hits: string[] = []
  for (const f of CSS_FILES) {
    if (varRe.test(stripComments(readFileSync(f, 'utf8')))) hits.push(relative(SRC, f).replace(/\\/g, '/'))
  }
  // ③ TS 侧: `var(--name)` (内联样式里的 var 引用) / `tokens.<camel>` /
  //    字符串字面量 `'--name'` (canvas 的 cssToken 按名字读)
  const keyRe = new RegExp(`\\b${camelCase(token)}\\b`)
  const literalRe = new RegExp(`['"\`]${token}['"\`]`)
  for (const f of TS_FILES) {
    const text = stripComments(readFileSync(f, 'utf8'))
    if (varRe.test(text) || keyRe.test(text) || literalRe.test(text)) {
      hits.push(relative(SRC, f).replace(/\\/g, '/'))
    }
  }
  return [...new Set(hits)]
}

describe('⭐⭐ 样式层不许留死 token (PRD F-13-b)', () => {
  it('扫描器本身有效: 它看得见 token, 也认得出"没人用"', () => {
    expect(TOKEN_NAMES.length, '没扫到 :root token —— 扫描路径失效了(守卫会假绿)').toBeGreaterThan(50)
    // 自检 1: 一个**确实在用**的 token 必须被认出来
    expect(referencesOf('--brand').length, '--brand 明明在用, 扫描器却没认出来').toBeGreaterThan(0)
    // 自检 2: 一个**谁都没用**的 token 必须被判成死的
    expect(referencesOf('--token-that-does-not-exist').length).toBe(0)
  })

  it('⭐⭐ tokens.css 里每个 token 都有引用 (声明不许悬空)', () => {
    const dead = TOKEN_NAMES.filter((n) => referencesOf(n).length === 0)
    expect(
      dead,
      `tokens.css 里有 ${dead.length} 个**死 token**: 声明了但全仓没有任何引用。\n`
        + `  ⇒ 死 token 不报错、不告警, 只是让样式层越滚越大。\n`
        + `  ⇒ 修法二选一: ① 删掉声明; ② 真的有地方要用, 就把它接上。\n`
        + `  ⇒ 若引用走的是 canvas 的 cssToken('--name'), 那是**字符串字面量**,\n`
        + `     本守卫已覆盖 (见文件头第 ③ 条)。\n`
        + dead.join('\n'),
    ).toEqual([])
  })

  it('⭐ 已退场的 13 个 token 不许回来 (防"删了又加回来")', () => {
    const removed = [
      '--tracking-body',
      '--text-3xl',
      '--card-padding',
      '--shadow-lg',
      '--shadow-xl',
      '--emp-hr-assistant-deep',
      '--emp-hr-assistant-accent',
      '--office-floor-line',
      '--office-wall-line',
      '--office-board-bg',
      '--office-board-frame',
      // 2026-12-21 DocCRM 对齐: 32px 档退场、32px 字号档并入 28
      '--space-8',
      '--text-2xl',
    ]
    const still = removed.filter((n) => TOKEN_NAMES.includes(n))
    expect(still, '这些 token 已经清零了, 不许复活').toEqual([])
  })

  it('⭐ 被"复活"的 3 个 token 必须真的有引用 (不是换了个地方悬空)', () => {
    // --brand-secondary: 软底改为 color-mix 派生; --leading-display: 标题行高;
    // --border-focus: 焦点环。三者都从"死"变成"活"。
    for (const n of ['--brand-secondary', '--leading-display', '--border-focus']) {
      expect(referencesOf(n).length, `${n} 复活了却没有引用 —— 还是死的`).toBeGreaterThan(0)
    }
  })
})
