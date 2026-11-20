#!/usr/bin/env node
/**
 * fe-ux-v6-diff-e2e.mjs — 比对两次 Playwright 运行的**失败清单**
 *
 * ⭐ 为什么要有它:
 *   这台机器上的浏览器级回归有一批**环境性**失败 (模型目录没挂载 ⇒ 检索/对话
 *   降级 ⇒ 一批用例超时)。只看"我这批红了 N 条"是没有意义的 ——
 *   有意义的是"**我这批比基线多红了哪几条**"。
 *   ⇒ 两次运行 (基线 / 本批) 的失败清单做差集。
 *
 * 用法: node fe-ux-v6-diff-e2e.mjs <基线输出.txt> <本批输出.txt>
 */
import { readFileSync } from 'node:fs'

function failures(file) {
  const text = readFileSync(file, 'utf8').replace(/\[[0-9;]*m/g, '')
  const out = new Set()
  for (const line of text.split(/\r?\n/)) {
    // list reporter 的失败行: "  1) [chromium] › e2e\xxx.spec.ts:12:3 › 标题"
    const m = /^\s*\d+\)\s+\[chromium\]\s+›\s+(.+)$/.exec(line)
    if (m) {
      const body = m[1].trim()
      // ⭐ 只取**ASCII** 部分 (spec 文件 + 行号): 两次运行的输出文件编码可能
      //   不同 (UTF-16 / UTF-8), 中文标题在两边都会被读成乱码 ⇒ 不能拿它当键。
      const spec = body.split('›')[0].trim()
      out.add(spec)
    }
  }
  return out
}

const [a, b] = process.argv.slice(2).map(failures)
const onlyA = [...a].filter((x) => !b.has(x))
const onlyB = [...b].filter((x) => !a.has(x))

console.log(`基线失败 ${a.size} 条 · 本批失败 ${b.size} 条`)
console.log(`\n=== 本批**新增**的失败 (本批引入的回归) ${onlyB.length} 条 ===`)
for (const x of onlyB) console.log('  + ' + x)
console.log(`\n=== 本批**修好**的 (基线红、本批绿) ${onlyA.length} 条 ===`)
for (const x of onlyA) console.log('  - ' + x)
process.exit(onlyB.length ? 1 : 0)
