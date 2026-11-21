#!/usr/bin/env node
/**
 * ============================================================
 * fe-ux-v7-rename-classnames.mjs — 批次 UX-v7 · c 类类名改名 (执行器)
 * ============================================================
 *
 * 做什么: 把对照表 (fe-ux-v7-classnames.mjs) 里的旧类名换成语义新名,
 *        **同批更新全部引用**: 样式层规则 / 组件 className / 单测 / e2e / 守卫 / 注释。
 *
 * 用法:
 *   node fe-ux-v7-rename-classnames.mjs <frontend-root> [--batch N] [--dry]
 *   --batch N   只改第 N 批 (默认全量)。已改过的批次是**幂等**的 (旧名不存在 ⇒ 跳过)。
 *   --dry       只报告要改什么, 不落盘。
 *
 * ⭐⭐ 为什么"基类"要一起摘掉:
 *   codemod 生成的类名是 `base--slug`: `base` 只是命名空间锚点, 它自己**没有规则**
 *   (只有 tokens.css 里的 `.skeleton` / `.stat-number` 例外)。
 *   改名后如果把 `base` 留在 className 里, 它就变成"有类名无规则"的孤儿类名
 *   ⇒ orphanClassGuard 变红 ⇒ 而这个红是**假的** (它本来就没样式)。
 *   ⇒ 改名时连同 base 一起摘掉; `.skeleton` / `.stat-number` 保留 (它们真有规则)。
 *
 * ⭐⭐ 为什么按"类名边界"替换, 不能用 includes:
 *   `stat-number--fs-xs` 是 `stat-number--fs-xs-c-muted` 的**前缀**。
 *   用 includes 替换会把长的那个先改坏 ⇒ 用 `(?<![A-Za-z0-9_-])OLD(?![A-Za-z0-9_-])`:
 *   边界里连 `-` 一起算 ⇒ 前缀名不会命中长名。
 *
 * ⭐⭐ 为什么基类摘除只发生在**字符串字面量**里:
 *   基类 token 只出现在 className 字符串里; 若在注释里删, 会把
 *   "这个锚点曾经存在" 的历史说明一起抹掉 ⇒ 只在字符串字面量里按 token 删。
 */

import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { RENAMES, KEEP_BASES } from './fe-ux-v7-classnames.mjs'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/.wtfe10/frontend'
const argv = process.argv.slice(3)
const DRY = argv.includes('--dry')
const batchArg = argv.find((a) => a.startsWith('--batch='))
const ONLY = batchArg ? Number(batchArg.split('=')[1]) : null

/* ── 要改的文件: 样式层 / 组件 / 单测 / e2e (`scripts/` 不参与, 见下) ── */
const SCAN_ROOTS = ['src', 'tests', 'e2e']
const EXTS = /\.(ts|tsx|css|mjs)$/

function walk(dir, out = []) {
  let entries
  try { entries = readdirSync(dir) } catch { return out }
  for (const name of entries) {
    if (name === 'node_modules' || name === 'dist' || name === 'coverage') continue
    const p = join(dir, name)
    let st
    try { st = statSync(p) } catch { continue }
    if (st.isDirectory()) walk(p, out)
    else if (EXTS.test(name)) out.push(p)
  }
  return out
}

const FILES = SCAN_ROOTS.flatMap((r) => walk(join(FRONTEND, r)))

/**
 * 自身排除: 改名**记录**住在这两个文件里 (对照表 + 执行器)
 * ⇒ 改它们 = 把对照表改成"新名 → 新名" (身份映射) ⇒ 守卫永远红。
 */
const SELF = new Set([
  'scripts/dev/fe-ux-v7-classnames.mjs',
  'scripts/dev/fe-ux-v7-rename-classnames.mjs',
])

/**
 * ⭐⭐ `scripts/` 整个目录**不参与**改名:
 *   里面的 `rename_snapshot_classes.mjs` / `fe-ux-v6-rename-b-group.mjs` /
 *   `mutation_probe.mjs` 是**历次批次的改名记录** (旧名 → 新名的对照表、
 *   以及"把旧名放回去才能证明守卫会红"的变异探针) ⇒ 改它们 = 改历史。
 *   ⭐ 更要紧的: 那些脚本里登记了上一批的**孤儿基类名单**
 *   (`['app-block', 'app-text', 'app-box', 'app-block-ai']`) ——
 *   那是"上一批摘掉的基类"的历史记录, 不是本批该摘的基类 ⇒ 摘了就把记录抹了。
 */
const SKIP_PREFIX = 'scripts/'

/* ── 改名表 (按批次过滤) ─────────────────────────────────────────── */
const pairs = RENAMES
  .filter((r) => ONLY == null || r.b === ONLY)
  .map((r) => [r.old, r.new])

if (pairs.length === 0) {
  console.error(`批次 ${ONLY} 没有条目`)
  process.exit(1)
}

/** 按长度降序: 先改长的, 免得短名先命中长的前缀 (边界规则已能挡住, 排序只是双保险)。 */
pairs.sort((a, b) => b[0].length - a[0].length)

const OLD_SET = new Set(pairs.map((p) => p[0]))
const NEW_SET = new Set(pairs.map((p) => p[1]))

/* ── 基类清单: 从旧名里取 `base--slug` 的 base, 扣掉真有规则的 ────── */
const BASES = new Set()
for (const [old] of pairs) {
  const i = old.indexOf('--')
  if (i > 0) BASES.add(old.slice(0, i))
}
const DROP_BASES = new Set([...BASES].filter((b) => !KEEP_BASES.has(b)))

/* ── 替换器 ──────────────────────────────────────────────────────── */
function esc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') }

function replaceOldTokens(text) {
  let out = text
  for (const [old, next] of pairs) {
    const re = new RegExp(`(?<![A-Za-z0-9_-])${esc(old)}(?![A-Za-z0-9_-])`, 'g')
    out = out.replace(re, next)
  }
  return out
}

/**
 * 摘掉基类 token。
 *
 * ⭐⭐ 只在 **src/ 下的组件**里做, 且只处理**含旧名的字符串字面量**
 * (那才是 className 列表):
 *   - `tests/` 里的大段模板字面量里也含旧类名 (断言用的), 那里摘 token 会改坏测试;
 *   - `scripts/` 是历次批次的改名记录, 一律不动。
 *
 * ⭐⭐ 摘 token 时**不许动空白**:
 *   第一版用 `split(/\s+/).join(' ')` 重排整个字面量 ⇒ 把一个跨多行的
 *   模板字面量压成了一行 (2026-11-21 实测: tests/uxv4DesignItems.test.ts 被压坏)。
 *   ⇒ 改成"只删掉基类 token 本身 + 它前面的空白", 其余字符逐字保留。
 */
function dropBaseTokens(text) {
  return text.replace(
    /("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)/g,
    (lit) => {
      const inner = lit.slice(1, -1)
      // ⭐ 判据用**新名** (旧名在这一步已经被换掉了): 含本批新名的字面量 = className 列表
      const hasNew = pairs.some(([, next]) =>
        new RegExp(`(?<![A-Za-z0-9_-])${esc(next)}(?![A-Za-z0-9_-])`).test(inner))
      if (!hasNew) return lit
      let out = inner
      for (const b of DROP_BASES) {
        out = out.replace(
          new RegExp(`\\s*(?<![A-Za-z0-9_-])${esc(b)}(?=\\s|$)`, 'g'),
          '',
        )
      }
      // 只清掉**首尾**的空白 (className 列表的首尾空白无意义), 中间的一律保留
      return lit[0] + out.replace(/^\s+/, '').replace(/\s+$/, '') + lit[lit.length - 1]
    },
  )
}

/* ── 主流程 ──────────────────────────────────────────────────────── */
const report = []
for (const abs of FILES) {
  const rel = relative(FRONTEND, abs).replace(/\\/g, '/')
  if (SELF.has(rel)) continue
  const before = readFileSync(abs, 'utf8')
  let after = replaceOldTokens(before)
  // 基类摘除只发生在 **src/ 下的组件**里 (tests/ 的字面量是断言, 不是 className)
  if (/^src[\\/]/.test(rel) && /\.(ts|tsx)$/.test(abs)) after = dropBaseTokens(after)
  if (after === before) continue
  // ⭐⭐ 改名**只许换字**, 不许动行数 —— 行数变了 = 改坏了结构 (第一版踩过:
  //   split/join 把跨行的模板字面量压成了一行 ⇒ 直接把测试文件改成了语法错误)。
  const beforeLines = before.split('\n').length
  const afterLines = after.split('\n').length
  if (beforeLines !== afterLines) {
    console.error(`\n⚠️ ${rel}: 行数从 ${beforeLines} 变成 ${afterLines} ⇒ 改坏了结构, 已回滚`)
    if (!DRY) writeFileSync(abs, before, 'utf8')
    process.exit(3)
  }
  const oldHits = [...OLD_SET].filter((o) => new RegExp(`(?<![A-Za-z0-9_-])${esc(o)}(?![A-Za-z0-9_-])`).test(after))
  // ⭐ 基类残留只在 **className 字面量** 里查:
  //   CSS 注释里提到某个基类 (历史说明) 是正常的, 不算残留。
  const baseHits = /\.tsx?$/.test(abs)
    ? [...DROP_BASES].filter((b) => {
        const re = new RegExp(`(?<![A-Za-z0-9_-])${esc(b)}(?![A-Za-z0-9_-])`)
        for (const m of after.matchAll(/className\s*=\s*(["'`])([^"'`]*)\1/g)) {
          if (m[2].split(/\s+/).some((tok) => re.test(tok))) return true
        }
        return false
      })
    : []
  report.push({ rel, oldHits, baseHits })
  if (!DRY) writeFileSync(abs, after, 'utf8')
}

const nOld = report.reduce((a, r) => a + r.oldHits.length, 0)
const nBase = report.reduce((a, r) => a + r.baseHits.length, 0)
console.log(`批次 ${ONLY ?? '全部'} · ${pairs.length} 条改名`)
console.log(`改动文件 ${report.length} 个`)
for (const r of report) {
  console.log(`  ${r.rel}  残留旧名 ${r.oldHits.length} · 残留基类 ${r.baseHits.length}`)
}
if (nOld || nBase) {
  console.error(`\n⚠️ 改完仍有残留: 旧名 ${nOld} · 基类 ${nBase} ⇒ 必须处理干净再提交`)
  process.exit(2)
}
console.log('\n✅ 旧名与基类残留 = 0')
