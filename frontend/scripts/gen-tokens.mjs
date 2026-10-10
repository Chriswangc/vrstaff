/**
 * gen-tokens.mjs — 设计 token 生成管线 (SPEC: antd-x-restyle-spec.md D1)
 *
 * tokens.css 是设计系统的唯一真相源; main.tsx 的 AntD ConfigProvider 需要
 * JS 字面量 (theme.token 读不到 CSS var), 过去靠人工在两处同步约 40 个 hex。
 * 本脚本把 tokens.css 的 :root 自定义属性解析出来, 生成
 * src/theme/tokens.gen.ts —— main.tsx 从生成物取值, 手工同步从此消失。
 *
 * 运行: npm run gen:tokens (已挂 predev / prebuild 钩子, dev/build 前自动跑)
 *
 * 同步性守卫: tests/tokensGenSync.test.ts 重新执行本文件的 parseTokensCss,
 * 与仓库里的生成物逐键比对 —— 改了 tokens.css 忘了重新生成会直接红。
 *
 * ⚠️ 生成物允许含裸 hex (darkOnlyTokens 白名单登记: 值唯一出处是 tokens.css,
 *    生成物只是投影)。反过来, 本文件产出的值**必须保持字面量**, 不要在
 *    tokens.css 里给会被 canvas 消费的 token (节点色/图表色) 写 var() 引用 ——
 *    getPropertyValue 返回未解析的 var() 字符串, G6/AntV 的 fillStyle 解析不了。
 */

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const CSS_PATH = join(ROOT, 'src', 'styles', 'tokens.css')
const OUT_PATH = join(ROOT, 'src', 'theme', 'tokens.gen.ts')

/**
 * 解析 CSS 文本里所有 :root 块的自定义属性。
 *
 * @returns 形如 { '--brand': '#4C82D6', ... } 的原始表 (键保留 -- 前缀,
 *          便于与 cssToken() 的参数形状对齐), 内部空白折叠为单空格。
 */
export function parseTokensCss(css) {
  // 剥块注释: tokens.css 的 :root 里几乎每行都有行内注释, 不剥会把
  // "/* 页面画布 */" 之类混进值里。数据 URL 里没有 "/*" 序列, 不受影响。
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '')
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

/** --bg-app → bgApp */
export function camelCase(name) {
  return name.replace(/^--/, '').replace(/-([a-zA-Z0-9])/g, (_, c) => c.toUpperCase())
}

const HEADER = `// ⚠️ GENERATED FILE — DO NOT EDIT
// 由 scripts/gen-tokens.mjs 从 src/styles/tokens.css 的 :root 块生成。
// 改色值请改 tokens.css, 然后 npm run gen:tokens (predev/prebuild 会自动跑)。
// 同步性由 tests/tokensGenSync.test.ts 守卫: tokens.css 变了而本文件没重新生成即红。
//
// 本文件允许含裸 hex (darkOnlyTokens 白名单已登记): 它是 tokens.css 的投影,
// 不是第二份真相源。值必须是字面量 —— canvas (G6/AntV) 消费方解析不了 var()。
`

/**
 * 生成 tokens.gen.ts 的完整源码。
 * @param tokens parseTokensCss 的输出 (键带 -- 前缀)
 */
export function generateTokensSource(tokens) {
  const entries = Object.entries(tokens)
  if (entries.length === 0) {
    throw new Error('tokens.css 里没解析到任何自定义属性 — 解析逻辑或文件坏了')
  }
  const lines = entries.map(([name, value]) => {
    const key = camelCase(name)
    // 值里的单引号转义 (字体栈里出现 'Outfit Variable')
    const lit = value.includes("'") ? JSON.stringify(value) : `'${value}'`
    return `  ${key}: ${lit},`
  })
  return `${HEADER}
export const tokens = {
${lines.join('\n')}
} as const

export type TokenKey = keyof typeof tokens
export type TokenValue = (typeof tokens)[TokenKey]
`
}

function main() {
  const css = readFileSync(CSS_PATH, 'utf8')
  const source = generateTokensSource(parseTokensCss(css))
  mkdirSync(dirname(OUT_PATH), { recursive: true })
  writeFileSync(OUT_PATH, source, 'utf8')
  const count = (source.match(/^  \w+:/gm) || []).length
  console.log(`[gen-tokens] ${count} tokens → src/theme/tokens.gen.ts`)
}

// 被测试 import 时不执行 main (pathToFileURL 处理 Windows 盘符路径)
const isDirectRun =
  process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href
if (isDirectRun) {
  main()
}
