/**
 * gen-tokens.mjs — 设计 token 生成管线 (SPEC: ia-restyle-spec.md §4.2)
 *
 * tokens.css 是设计系统的唯一真相源; main.tsx 的 AntD ConfigProvider 需要
 * JS 字面量 (theme.token 读不到 CSS var), 过去靠人工在两处同步约 40 个 hex。
 * 本脚本把 tokens.css 的自定义属性解析出来, 生成 src/theme/tokens.gen.ts
 * —— main.tsx 从生成物取值, 手工同步从此消失。
 *
 * ⭐ 2026-10-29 双模块 IA 重塑: **单档** (SPEC §4.2)。
 *   上一轮是「浅/深双主题」—— 解析**两个块** (:root 与 [data-theme="dark"]),
 *   生成两张表 (tokens / darkTokens)。本轮把 `[data-theme="dark"]` 块整体删除,
 *   于是:
 *     · 解析只认 :root 一块;
 *     · 生成物只留 `tokens` 一张表 (darkTokens / themeTokenMaps 一起退场);
 *     · 少一档 = 少一套"两档必须对齐"的维护负担, 也少一个
 *       "深色档漏覆盖某个 token" 的半残态。
 *
 * 运行: npm run gen:tokens (已挂 predev / prebuild 钩子, dev/build 前自动跑)
 *
 * 同步性守卫: tests/tokensGenSync.test.ts 重新执行本文件的 parseThemeTokens,
 * 与仓库里的生成物逐键比对 —— 改了 tokens.css 忘了重新生成会直接红。
 *
 * ⚠️ 生成物允许含裸 hex (themeTokens 白名单登记: 值唯一出处是 tokens.css,
 *    生成物只是投影)。反过来, 本文件产出的值**必须保持字面量**, 不要在
 *    tokens.css 里给会被 canvas 消费的 token (节点色/图表色) 写 var() 引用。
 */

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const CSS_PATH = join(ROOT, 'src', 'styles', 'tokens.css')
const OUT_PATH = join(ROOT, 'src', 'theme', 'tokens.gen.ts')

/**
 * 剥掉块注释后, 解析一段 CSS 文本里的自定义属性。
 * (tokens.css 的块里几乎每行都有行内注释, 不剥会把注释混进值里。)
 */
function parseDeclarations(block) {
  const stripped = block.replace(/\/\*[\s\S]*?\*\//g, '')
  const tokens = {}
  const re = /--([a-zA-Z0-9-]+)\s*:\s*([^;]+);/g
  let m
  while ((m = re.exec(stripped)) !== null) {
    const [, name, rawValue] = m
    // 多行值 (--font-display / --shadow-diffusion) 的换行与缩进折叠成单空格
    tokens[`--${name}`] = rawValue.replace(/\s+/g, ' ').trim()
  }
  return tokens
}

/**
 * 解析 tokens.css 的 **:root** 块 (单档)。
 *
 * ⚠️ 必须按块解析而不是全文件正则: tokens.css 里除了 :root 还有大量
 *   组件级规则 (.ant-table {...} 等), 全文件扫描会把它们里的自定义属性
 *   混进 token 表 —— 那些不是 token。
 *
 * @returns {Record<string,string>} token 名(带 --) → 值
 */
export function parseThemeTokens(css) {
  const blockRe = /:root\s*\{([^{}]*)\}/g
  const tokens = {}
  let m
  while ((m = blockRe.exec(css)) !== null) {
    Object.assign(tokens, parseDeclarations(m[1]))
  }
  if (Object.keys(tokens).length === 0) {
    throw new Error('tokens.css 里没解析到 :root token — 解析逻辑或文件坏了')
  }
  return tokens
}

/** 兼容别名: 旧消费方只关心这一张表。 */
export function parseTokensCss(css) {
  return parseThemeTokens(css)
}

/** --bg-app → bgApp */
export function camelCase(name) {
  return name.replace(/^--/, '').replace(/-([a-zA-Z0-9])/g, (_, c) => c.toUpperCase())
}

const HEADER = `// ⚠️ GENERATED FILE — DO NOT EDIT
// 由 scripts/gen-tokens.mjs 从 src/styles/tokens.css 生成 (:root 单档)。
// 改色值请改 tokens.css, 然后 npm run gen:tokens (predev/prebuild 会自动跑)。
// 同步性由 tests/tokensGenSync.test.ts 守卫: tokens.css 变了而本文件没重新生成即红。
//
// 本文件允许含裸 hex (themeTokens 白名单已登记): 它是 tokens.css 的投影,
// 不是第二份真相源。值必须是字面量 —— canvas (G6/AntV) 消费方解析不了 var()。
`

function renderTable(tokens) {
  const lines = Object.entries(tokens).map(([name, value]) => {
    const key = camelCase(name)
    // 值里的单引号转义 (字体栈里出现 'Inter Variable')
    const lit = value.includes("'") ? JSON.stringify(value) : `'${value}'`
    return `  ${key}: ${lit},`
  })
  return lines.join('\n')
}

/**
 * 生成 tokens.gen.ts 的完整源码。
 * @param parsed parseThemeTokens 的输出
 */
export function generateTokensSource(parsed) {
  return `${HEADER}
export const tokens = {
${renderTable(parsed)}
} as const

export type TokenKey = keyof typeof tokens
export type TokenValue = (typeof tokens)[TokenKey]
`
}

function main() {
  const css = readFileSync(CSS_PATH, 'utf8')
  const parsed = parseThemeTokens(css)
  mkdirSync(dirname(OUT_PATH), { recursive: true })
  writeFileSync(OUT_PATH, generateTokensSource(parsed), 'utf8')
  console.log(`[gen-tokens] tokens=${Object.keys(parsed).length} → src/theme/tokens.gen.ts`)
}

// 被测试 import 时不执行 main (pathToFileURL 处理 Windows 盘符路径)
const isDirectRun =
  process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href
if (isDirectRun) {
  main()
}
