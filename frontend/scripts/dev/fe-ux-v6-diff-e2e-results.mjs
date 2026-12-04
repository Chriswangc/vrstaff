#!/usr/bin/env node
/**
 * fe-ux-v6-diff-e2e-results.mjs — 比对两次 Playwright 运行的**失败目录**
 *   (test-results/ 下每个失败用例一个目录, 目录名 = spec 文件名 + 用例标题)
 *
 * ⭐ 为什么用目录而不是输出文本:
 *   输出文本经 PowerShell 重定向是 UTF-16, 中文标题在两边都是乱码;
 *   而 test-results 的**目录名**由 Playwright 写成 UTF-16 文件名, 两边编码一致
 *   ⇒ 可以直接比。
 *
 * 用法: node fe-ux-v6-diff-e2e-results.mjs <基线 test-results> <本批 test-results>
 */
import { readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

function dirs(root) {
  const out = new Set()
  for (const name of readdirSync(root)) {
    const p = join(root, name)
    if (name.startsWith('.playwright-artifacts')) continue
    try {
      if (!statSync(p).isDirectory()) continue
    } catch {
      continue
    }
    out.add(name)
  }
  return out
}

const [a, b] = process.argv.slice(2).map(dirs)
const onlyA = [...a].filter((x) => !b.has(x))
const onlyB = [...b].filter((x) => !a.has(x))

console.log(`基线失败目录 ${a.size} 个 · 本批失败目录 ${b.size} 个`)
console.log(`\n=== 本批**新增**的失败 (本批引入的回归) ${onlyB.length} 个 ===`)
for (const x of onlyB.sort()) console.log('  + ' + x)
console.log(`\n=== 本批**不再**失败的 (基线红、本批绿) ${onlyA.length} 个 ===`)
for (const x of onlyA.sort()) console.log('  - ' + x)
process.exit(onlyB.length ? 1 : 0)
