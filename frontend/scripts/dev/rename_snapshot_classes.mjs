#!/usr/bin/env node
/**
 * rename_snapshot_classes.mjs — 批次 UX-v5 · 设计 P2-1: 快照类名改语义名
 *
 * ── 为什么要有这条脚本 (而不是手改 41 个文件) ────────────────────────
 *   快照类名的特点是"**同一个名字散在 5 个地方**": CSS 规则、组件的
 *   className、单测的断言、e2e 的选择器、守卫的正则。
 *   手改 ⇒ 漏一处就出现"类名有规则但没人用"(死规则) 或
 *   "源码在用但样式层没有"(样式悄悄失效) —— 而这两种都**不会报错**。
 *   ⇒ 改名必须是**一次性的、可重跑的、且能自证**的替换。
 *
 * ── 挑哪 19 条 (判据) ────────────────────────────────────────────────
 *   ① **名实不符**: 类名编码的声明与规则体里**真正**声明的对不上
 *      (例: `.chat-block-fx-2--fx-1-…` 写的是 flex:1, 规则体却是
 *       `flex: 0 0 auto`) —— 这类最要命: 后来人照着名字改, 改错地方;
 *   ② **机器快照**: 名字末尾带 6 位哈希 (`-1u4djz`) ⇒ 人读不出是什么,
 *      而且**两个只差哈希的名字**(`…-1u7g4m` / `…-1h5b4x`)谁也分不清;
 *   ③ 命中上面两条的, 按"出现在核心视图 + 被引用最多"排序取 19 条。
 *
 * ── 改名纪律 ──────────────────────────────────────────────────────────
 *   · **新名字必须反映真实声明** —— 不是把乱码换成另一个乱码;
 *   · 类名与组件**同批改** (脚本一次跑完, CSS / 组件 / 单测 / e2e 一起);
 *   · 改完**旧名字全仓 0 残留** (脚本自检, 守卫再钉一遍);
 *   · 顺带清掉**因此变成孤儿**的基础类名 (codemod 的 "base--slug" 锚点)。
 *
 * 用法: node scripts/dev/rename_snapshot_classes.mjs [--write]
 */
import { readdirSync, readFileSync, writeFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const ROOT = process.cwd()
const WRITE = process.argv.includes('--write')

/**
 * 19 条映射: 旧类名 → 新语义名。
 *
 * ⭐ 新名的取法: 说清"**这是什么东西**"(元素的角色), 而不是"它长什么样"
 *   —— 样子会变, 角色不会。
 */
const RENAMES = {
  // ---------------- chat.css: 对话页 ----------------
  'chat-block--d-flex-ai-center-g-4-mt-12-pt-10-bdt-1px-solid-v-1wqz9p': 'chat-actions-bar',
  'chat-block-fx-2--fx-1-d-flex-ai-center-jc-fs-p-24px-maw-chat-max-width-m-0-auto-w-full':
    'chat-empty-welcome',
  'chat-block-fs2--fs2-0-p-12px-24px-20px-maw-chat-max-width-w-full-1u4djz': 'chat-composer',
  'chat-block-pos--pos-abs-l-0-r-0-b-full-h-24-pe-none-bg-linear-gr-1wqqhb': 'chat-composer-fade',
  'chat-block-fs2-2--fs2-0-maw-chat-max-width-w-full-m-0-auto-p-8px-2-cotjoy': 'chat-error-banner',
  'chat-block-fs2-3--fs2-0-maw-chat-max-width-w-full-m-0-auto-p-12px--xkks60': 'chat-stopped-banner',
  'tp-block-w--w-16-h-16-br-50pct-bg-brand-soft-c-brand-text-fs-108av8': 'tp-step-dot',
  'eab-block-fs--fs-sm-fw-500-c-primary-mw-0-ov-hidden-tov-ellips-f0jyex': 'eab-item-title',

  // ---------------- employees.css: 员工模块 ----------------
  'chief-block-d-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-sp-8siquq': 'chief-card-grid',
  'chief-block-d--d-flex-ai-center-g-space-4-p-space-5-bg-bg-subtl-1kq63g': 'chief-card-head',
  'roster-box-lh--fs-sm-c-secondary-lh-1d6-mh-40': 'roster-summary',
  'chief-box-m-2--m-var-space-2-0-0-fs-sm-c-secondary-lh-1d6': 'chief-subtitle',
  'chief-box-mt--mt-space-1-fs-sm-c-secondary-lh-1d6': 'chief-meta',
  'panel-hover--d-flex-ai-center-jc-between-g-space-2-p-var-spac-bzo9rj': 'panel-row',
  'panel-hover--d-flex-fd-col-ai-stretch-ta-left-g-space-3-p-spa-1u7g4m': 'panel-stack',
  'panel-hover--d-flex-fd-col-ai-stretch-ta-left-g-space-3-p-spa-1h5b4x': 'panel-stack-accent',

  // ---------------- knowledge.css: 知识库 ----------------
  'doc-block--d-flex-ai-center-g-space-4-fw2-wrap-p-10px-12px--bokee4': 'doc-toolbar',
  'docperm-box-p--p-12-bg-bg-hover-br-radius-lg-bd-1px-solid-var-b-1kheq5': 'docperm-panel',

  // ---------------- workforce.css: 编排与观测 ----------------
  'obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3': 'obs-metric-card',
}

const DIRS = ['src', 'tests', 'e2e']

function walk(dir, out = []) {
  if (!exists(dir)) return out
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.(ts|tsx|css|html|md)$/.test(p)) out.push(p)
  }
  return out
}
function exists(p) {
  try {
    statSync(p)
    return true
  } catch {
    return false
  }
}

const files = []
for (const d of DIRS) walk(join(ROOT, d), files)

const changed = []
let hits = 0

/** 受影响的基础类名 (codemod 的 "base--slug" 锚点) —— 改名后它们可能变成孤儿。 */
const affectedBases = new Set(
  Object.keys(RENAMES).map((n) => n.slice(0, n.indexOf('--'))),
)

for (const abs of files) {
  const before = readFileSync(abs, 'utf8')
  let after = before
  for (const [oldName, newName] of Object.entries(RENAMES)) {
    const re = new RegExp(oldName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'g')
    const n = (after.match(re) || []).length
    if (n === 0) continue
    hits += n
    after = after.replace(re, newName)
  }
  if (after !== before) {
    changed.push({ file: relative(ROOT, abs).replace(/\\/g, '/'), after })
    if (WRITE) writeFileSync(abs, after, 'utf8')
  }
}

// ── 第二步: 清掉因此变成孤儿的基础类名 ────────────────────────────────
//   codemod 的形态是 `class="base base--slug"`; 改名后 `base--slug` 变成了
//   语义名, 而 `base` 自己**没有规则** ⇒ 它成了"有类名无规则"的孤儿。
//   ⇒ 只在"同一个 className 里同时出现新名与旧 base"的地方摘掉旧 base。
if (WRITE) {
  const cssBlob = files
    .filter((f) => f.endsWith('.css'))
    .map((f) => readFileSync(f, 'utf8'))
    .join('\n')
  const baseHasRule = (base) =>
    new RegExp(`(^|[,{\\s])\\.${base.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`).test(cssBlob)

  let dropped = 0
  for (const abs of files) {
    if (abs.endsWith('.css')) continue
    const before = readFileSync(abs, 'utf8')
    let after = before
    for (const [oldName, newName] of Object.entries(RENAMES)) {
      const base = oldName.slice(0, oldName.indexOf('--'))
      if (baseHasRule(base)) continue
      // className="base newName ..." ⇒ 摘掉 base
      const re = new RegExp(
        `((?:className|class)\\s*=\\s*["'\`][^"'\`]*?\\b)${base.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b([^"'\`]*?${newName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}[^"'\`]*?["'\`])`,
        'g',
      )
      after = after.replace(re, (m, head, tail) => {
        dropped += 1
        return head + tail.replace(new RegExp(`\\s+${base.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`), '')
      })
    }
    if (after !== before) writeFileSync(abs, after, 'utf8')
  }
  console.log(`摘掉孤儿基础类名 ${dropped} 处`)
}

console.log(`=== 改名映射 ${Object.keys(RENAMES).length} 条 ===`)
console.log(`命中 ${hits} 处, 改动 ${changed.length} 个文件${WRITE ? '' : ' (dry-run)'}`)
for (const c of changed) console.log('  ' + c.file)

// ── 自检: 旧名字必须 0 残留 ────────────────────────────────────────────
const leftovers = []
for (const abs of files) {
  const text = readFileSync(abs, 'utf8')
  for (const oldName of Object.keys(RENAMES)) {
    if (text.includes(oldName)) {
      leftovers.push(`${relative(ROOT, abs).replace(/\\/g, '/')}: ${oldName}`)
    }
  }
}
if (leftovers.length) {
  if (!WRITE) {
    console.log(`\n(dry-run) 旧类名还有 ${leftovers.length} 处残留 —— 写盘后应为 0`)
  } else {
    console.error(`\n❌ 旧类名还有 ${leftovers.length} 处残留:`)
    for (const l of leftovers) console.error('  ' + l)
    process.exit(1)
  }
} else {
  console.log('\n✅ 旧类名全仓 0 残留')
}
