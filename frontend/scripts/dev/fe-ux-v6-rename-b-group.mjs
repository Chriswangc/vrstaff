#!/usr/bin/env node
/**
 * fe-ux-v6-rename-b-group.mjs — 批次 UX-v6 · P3 (B 组): 语义类名改名
 *
 * ── 为什么要有这条脚本 ────────────────────────────────────────────────────
 *   快照类名的特点是"**同一个名字散在 5 个地方**": CSS 规则、组件的
 *   className、单测的断言、e2e 的选择器、守卫的正则。
 *   手改 ⇒ 漏一处就出现"类名有规则但没人用"(死规则) 或
 *   "源码在用但样式层没有"(样式悄悄失效) —— 而这两种都**不会报错**。
 *
 * ── 本批挑哪 64 条 (判据, 机器判定) ────────────────────────────────────
 *   ① **a) 机器快照名** 32 条: 名字末尾带 6 位哈希 (`-1u4djz`)
 *      ⇒ 人读不出是什么, 而且两个只差哈希的名字谁也分不清;
 *   ② **b) 名实不符** 32 条: 类名编码的声明与规则体里**真正**声明的对不上
 *      ⇒ 后来人照着名字改, 会改错地方。
 *   判据脚本: scripts/dev/fe-ux-v6-inventory-css.mjs (复用 codemod 的
 *   slug 规则 ⇒ 判定口径与生成端一致)。
 *   ⚠️ 其中 2 条 (`handoff-text--fs-base-lh-1d9-c-secondary` /
 *      `rcfg-text-lh--fs-xs-c-muted-lh-1d6`) 是**本批 C 组改声明带出来的**
 *      —— C 组把它们的 line-height 从字面量改成 token 后, 名字里编码的旧值
 *      就不成立了 ⇒ 留着一个骗人的名字比改掉更糟。
 *
 * ── ⭐⭐ 前缀口径 (2026-11-20 技术总监的真实事故) ──────────────────────
 *   "旧类名 0 残留" 只查**完整旧名**是不够的 —— e2e 里常写**前缀选择器**
 *   (`.chief-row-gtc` 指向的是旧名 `chief-row-gtc--d-flex-…` 的前半截)
 *   ⇒ 完整旧名查不到它, 浏览器级用例却一直红。
 *   ⇒ 本脚本除"完整旧名 0 残留"外, 还查**前缀口径**:
 *     改名后凡是"已无自己规则的基础类"还出现在 e2e 选择器里 ⇒ 报错退出。
 *
 * ── 改名纪律 ────────────────────────────────────────────────────────────
 *   · **新名字必须反映真实声明** —— 不是把乱码换成另一个乱码;
 *   · 类名与组件**同批改** (脚本一次跑完, CSS / 组件 / 单测 / e2e 一起);
 *   · 改完**旧名字全仓 0 残留** (含前缀口径), 守卫再钉一遍;
 *   · 顺带清掉**因此变成孤儿**的基础类名 (codemod 的 "base--slug" 锚点)。
 *
 * 用法: node scripts/dev/fe-ux-v6-rename-b-group.mjs [--write]
 */
import { readdirSync, readFileSync, writeFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const ROOT = process.cwd()
const WRITE = process.argv.includes('--write')

/**
 * 64 条映射: 旧类名 → 新语义名。
 *
 * ⭐ 新名的取法: 说清"**这是什么东西**"(元素的角色), 而不是"它长什么样"
 *   —— 样子会变, 角色不会。
 * ⭐ 前缀沿用所在视图 (admin-/app-/chat-/employees-/knowledge-/workforce-),
 *   避免跨视图撞名 (cssFileSemantics 的"一个类名只住在一个视图文件")。
 */
const RENAMES = {
  // ---------------- shell.css: 品牌位 ----------------
  'brand-block--d-inline-flex-ai-center-jc-center-w-64-h-64-br-r-1u4e1e': 'brand-mark-box',

  // ---------------- admin.css: 管理台 ----------------
  'code-block--d-flex-fd-col-mh-0-bg-code-bg-bd-1px-solid-var-c-1djqe5': 'admin-code-panel',
  'code-block-ai--d-flex-ai-center-g-space-2-p-6px-12px-bdb-1px-so-z1x52e': 'admin-code-head',
  'code-block-m--m-0-p-10px-12px-ov-auto-ff-font-mono-fs-12-lh-1d-ihjg7p': 'admin-code-body',
  'err-box--m-space-6-p-space-6-bg-bg-canvas-bd-1px-solid-va-lf5kq4': 'admin-error-panel',
  'err-box-p--p-6px-12px-bd-1px-solid-var-border-default-bg-bg-1x7rys': 'admin-error-notice',
  'login-box--w-380-p-40px-32px-bg-bg-canvas-bd-1px-solid-var--1pye1k': 'admin-login-card',
  'usrm-text-c--c-muted-fs-12': 'admin-user-hint',

  // ---------------- app.css: 应用外壳 ----------------
  'skeleton--w-160-h-16-br-4': 'app-skeleton-bar',

  // ---------------- chat.css: 对话与思考过程 ----------------
  'chat-box-fw--fs-xs-fw-600-c-muted-ls-0d4-mb-6': 'chat-bubble-footnote',
  'eab-block--d-flex-fd-col-g-space-2-p-space-3-mb-space-3-bg--bi0088': 'chat-employee-activity-panel',
  'eab-row-ff-2--ff-font-mono-c-secondary-ov-hidden-tov-ellipsis--guf1rf': 'chat-employee-activity-meta',
  'side-block-p--p-12px-12px-8px-bdb-1px-solid-var-border-subtle--1yhvku': 'chat-side-section',
  'side-row-fx--fx-1-ov-auto': 'chat-side-scroll-list',
  'tp-box-h--h-full-br-3-tr-width-d2s-ease': 'chat-progress-track',
  'tp-box-ml--ml-6-c-muted-fs-11': 'chat-progress-caption',
  'tp-box-p--p-4px-0-fs-12': 'chat-progress-item',
  'rail-block-d--d-flex-ai-center-g-8-mh-24-cur-pointer-us-none-b-125hxl': 'chat-rail-item',
  'handoff-box--m-12px-0-4px-p-14px-16px-br-radius-xl-tr-backgro-9x5l8s': 'chat-handoff-card',
  'handoff-text--fs-base-lh-1d9-c-secondary': 'chat-handoff-text',

  // ---------------- employees.css: 员工模块 ----------------
  'chief-box--m-0-0-var-space-3-ff-font-display-fs-base-fw-600-1v590c': 'employees-chief-section-title',
  'chief-box-m--m-0-ff-font-display-fs-text-2xl-fw-600-ls-0d02em-1bwyws': 'employees-chief-heading',
  'roster-box-m-2--m-0-ff-font-display-fs-text-2xl-fw-600-ls-0d02em-1bwyws': 'employees-roster-heading',
  'chief-box-p--p-space-4-bg-bg-subtle-bd-1px-solid-var-border-d-159rlg': 'employees-chief-panel',
  'stagger-in--p-space-4-bg-bg-subtle-bd-1px-solid-var-border-d-159rlg': 'employees-stagger-panel',
  'chief-row--d-flex-fw-wrap-g-space-3': 'employees-chief-row',
  'chief-row-gtc--d-flex-fw-wrap-g-space-3': 'employees-chief-grid-row',
  'chief-row-item--fb-1-1-card-cols': 'employees-card-cell',
  'chief-row-gtc-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-space-3': 'employees-card-grid',
  'panel-hover--d-flex-ai-center-g-space-3-p-var-space-3-var-spa-xuoh65': 'employees-card-row',
  'panel-hover--d-flex-ai-baseline-jc-between-g-space-2-p-var-sp-1py7d9': 'employees-card-head',
  'roster-text--ff-font-display-fs-lg-fw-600-ls-0d01em-c-primary-lh-1d3': 'employees-roster-title',
  'roster-box-fs--fs-xs-bd-1px-solid-var-border-subtle-br-radius-s-1ezc79': 'employees-roster-chip',
  'chip-block--d-inline-flex-ai-center-g-6-h-20-p-0-8px-br-radi-b5y03w': 'employees-status-chip',
  'ws-block-p--p-var-space-5-var-space-6-bdb-1px-solid-var-bord-tgrdcm': 'employees-workspace-section',
  'ws-box--m-0-ff-font-display-fs-xl-fw-600-ls-0d02em-c-pri-14pfy3': 'employees-workspace-heading',
  'ws-block-fs--fs-sm-c-muted-mt-space-1-ov-hidden-tov-ellipsis--47enkp': 'employees-workspace-subtitle',
  'ws-block-w--w-full-d-flex-ai-center-jc-between-g-12-p-12-bg--1g9ap9': 'employees-workspace-toolbar',
  'oed-block--d-flex-ai-center-g-12-pb-space-3-mb-space-3-bdb--f3si80': 'employees-oed-section-head',

  // ---------------- knowledge.css: 知识库 ----------------
  'docdetail-name--fs-md-c-primary': 'knowledge-doc-name',
  'doc-row--d-flex-ai-center-jc-space-between-mb-8': 'knowledge-doc-row',
  'skeleton--w-60-h-16-br-4': 'knowledge-skeleton-bar-sm',
  'docperm-text--c-muted-fs-12': 'knowledge-doc-permission-note',
  'skeleton--w-140-h-12-br-4-mb-12': 'knowledge-skeleton-line-140',
  'skeleton--w-220-h-12-br-4-mb-12': 'knowledge-skeleton-line-220',
  'skeleton--w-180-h-12-br-4': 'knowledge-skeleton-line-180',
  'skeleton--w-60pct-h-12-br-4-mb-10': 'knowledge-skeleton-line-60pct',
  'skeleton--w-90pct-h-12-br-4-mb-10': 'knowledge-skeleton-line-90pct',
  'skeleton--w-70pct-h-12-br-4': 'knowledge-skeleton-line-70pct',
  'rcfg-box-w--w-8-h-8-br-2-fs2-0': 'knowledge-retrieval-swatch',
  'rcfg-text-lh--fs-xs-c-muted-lh-1d6': 'knowledge-retrieval-hint',
  'rcfg-block-d--d-inline-flex-ai-center-g-6-fs-xs-c-secondary-fw-5vc9ut': 'knowledge-retrieval-config-row',

  // ---------------- workforce.css: 编排与观测 ----------------
  'dash-row--fx-1-c-primary-fs-base-ov-hidden-tov-ellipsis-ws-nowrap': 'workforce-dashboard-row',
  'dag-block--d-flex-fd-col-h-full-mh-0-p-space-4-bg-bg-canvas-thoctv': 'workforce-dag-canvas',
  'dag-box--w-10-h-10-br-3-bg-node-fill-fs2-0': 'workforce-dag-node-dot',
  'stat-number--fs-20-fw-600': 'workforce-metric-value',
  'obs-text--ff-font-mono-fs-12': 'workforce-obs-mono-cell',
  'orch-text-ff--ff-font-mono-fs-12': 'workforce-orch-mono-text',
  'stat-number--fs-12': 'workforce-metric-value-sm',
  'orch-text-ff-2--ff-font-mono-fs-11-c-muted': 'workforce-orch-mono-caption',
  'orch-block-fx-2--fx-1-mw-0-d-flex-fd-col-bg-bg-canvas-bd-1px-soli-17cm1n': 'workforce-orchestration-body',
  'orch-block-ai-3--d-flex-ai-center-g-10-p-8px-12px-bdb-1px-solid-v-t8wixc': 'workforce-orchestration-section-head',
  'trd-box-mb--mb-12-p-8px-12px-br-6-bg-bg-hover-bd-1px-solid-v-1qzoz0': 'workforce-trace-drawer-block',
  'wf-text-op--op-0d45-fs-12': 'workforce-muted-note',
}

// ── 实现 ────────────────────────────────────────────────────────────────

const DIRS = ['src', 'tests', 'e2e']

function exists(p) {
  try {
    statSync(p)
    return true
  } catch {
    return false
  }
}

function walk(dir, out = []) {
  if (!exists(dir)) return out
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.(ts|tsx|css|html|md)$/.test(p)) out.push(p)
  }
  return out
}

function esc(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

const files = []
for (const d of DIRS) walk(join(ROOT, d), files)

/**
 * ⭐⭐ **改名记录本身不许被改名脚本改写**:
 *   tests/snapshotClassRename.test.ts 里存着"旧名 → 新名"的对照表 ——
 *   脚本把它一起替换掉, 那张表就变成了"新名 → 新名"(身份映射),
 *   于是守卫的"旧名 0 残留"变成在查**新名** ⇒ 永远红。
 *   ⇒ 这些文件从替换范围里排除 (它们的旧名出现是**故意**的)。
 */
const RECORD_FILES = new Set([
  'tests/snapshotClassRename.test.ts',
  'scripts/dev/rename_snapshot_classes.mjs',
  'scripts/dev/fe-ux-v6-rename-b-group.mjs',
  'scripts/dev/fe-ux-v6-patch-c-group.mjs',
  'scripts/dev/mutation_probe.mjs',
])

/**
 * ⭐ 改名必须**先长后短**:
 *   `skeleton--w-60-h-16-br-4` 与 `skeleton--w-60pct-h-12-br-4-mb-10` 这类
 *   名字里, 短的名字是长的名字的**前缀** ⇒ 先替换短的会把长的也改坏。
 */
const RENAME_ENTRIES = Object.entries(RENAMES).sort((a, b) => b[0].length - a[0].length)

const changed = []
let hits = 0

for (const abs of files) {
  const rel = relative(ROOT, abs).replace(/\\/g, '/')
  if (RECORD_FILES.has(rel)) continue
  const before = readFileSync(abs, 'utf8')
  let after = before
  for (const [oldName, newName] of RENAME_ENTRIES) {
    const re = new RegExp(esc(oldName), 'g')
    const n = (after.match(re) || []).length
    if (n === 0) continue
    hits += n
    after = after.replace(re, newName)
  }
  if (after !== before) {
    changed.push({ file: rel, after })
  }
}

// ── 第二步: 清掉因此变成孤儿的基础类名 ────────────────────────────────
//   codemod 的形态是 `class="base base--slug"`; 改名后 `base--slug` 变成了
//   语义名, 而 `base` 自己**没有规则** ⇒ 它成了"有类名无规则"的孤儿。
const cssBlob = files
  .filter((f) => f.endsWith('.css'))
  .map((f) => readFileSync(f, 'utf8'))
  .join('\n')

/** 这个基础类在样式层**自己有没有规则** (有 ⇒ 它是合法的公共类)。 */
function baseHasRule(base) {
  return new RegExp(`(^|[,{\\s])\\.${esc(base)}(?![A-Za-z0-9_-])`, 'm').test(cssBlob)
}

const orphanBases = new Set(
  Object.keys(RENAMES)
    .map((n) => n.slice(0, n.indexOf('--')))
    .filter((b) => !baseHasRule(b)),
)

/**
 * ⭐ 派单点名要摘的 4 个孤儿基础类 (它们的 `--` 兄弟是 c 类, 本批不改名,
 *   但基础类自己在样式层**没有规则** ⇒ 留着就是"有类名无规则")。
 */
for (const b of ['app-block', 'app-text', 'app-box', 'app-block-ai']) {
  if (!baseHasRule(b)) orphanBases.add(b)
}

/**
 * 从一个 className 属性值里摘掉孤儿基础类。
 *
 * ⭐ 为什么"连同它**后面**的空白"一起摘:
 *   摘掉 token 却留下它前面的空格 ⇒ `className=" foo"`(多一个前导空格)。
 *   ⇒ 删 token + 它后面的空白; 若它在末尾, 删它前面的空白。
 * ⭐ 为什么不能用 split/join:
 *   模板串里有插值 (`` className={`a b${x ? ` ${y}` : ''}`} ``),
 *   切分再拼会改掉 token 之间的空格 ⇒ 模板被改坏。
 */
function stripOrphanTokens(value, orphans) {
  let out = value
  for (const b of orphans) {
    const e = esc(b)
    // token 在中间或开头 ⇒ 连同后面的空白一起删
    out = out.replace(new RegExp(`${e}\\s+`, 'g'), '')
    // token 在末尾 ⇒ 连同前面的空白一起删
    out = out.replace(new RegExp(`\\s+${e}$`, 'g'), '')
    // 值里只有它一个
    out = out.replace(new RegExp(`^${e}$`, 'g'), '')
  }
  return out
}

/**
 * 找出 className / class 属性里的**静态**部分并摘掉孤儿基础类。
 *
 * ⭐ 三种写法都要覆盖 (少一种就漏):
 *   ① className="a b"            —— 普通引号
 *   ② className={`a b${x}`}      —— 模板串, 静态部分在 ${} 之前
 *   ③ className={`a b`}          —— 模板串, 整个都是静态
 *   ④ className={`a b${x ? 'c' : 'd'}`} —— 模板串里**带引号** ⇒
 *      "按引号配对"的正则会在引号处截断 ⇒ 必须按 ${ 切静态部分。
 */
function cleanClassAttributes(text, orphans) {
  let out = text
  // ② 模板串里 ${} 之前的静态部分
  out = out.replace(
    /(\bclass(?:Name)?\s*=\s*\{?\s*`)([^`]*?)(\$\{)/g,
    (m, head, body, tail) => `${head}${stripOrphanTokens(body, orphans)}${tail}`,
  )
  // ① 普通引号
  out = out.replace(
    /(\bclass(?:Name)?\s*=\s*)(["'])([^"']*)\2/g,
    (m, head, q, body) => `${head}${q}${stripOrphanTokens(body, orphans)}${q}`,
  )
  // ③ 没有插值的模板串
  out = out.replace(
    /(\bclass(?:Name)?\s*=\s*\{?\s*`)([^`$]*)`/g,
    (m, head, body) => `${head}${stripOrphanTokens(body, orphans)}\``,
  )
  return out
}

/** 统计一个 className 属性值里有几个孤儿基础类 token。 */
function countOrphanTokens(value, orphans) {
  let n = 0
  for (const m of value.matchAll(/(^|\s+)(\S+)/g)) if (orphans.has(m[2])) n += 1
  return n
}

/**
 * 摘孤儿基础类这一步要跑遍**所有**非 CSS 文件 (不只是被改过名的那些):
 *   这一步是**幂等**的, 而且它的输入是"改名之后"的内容 ——
 *   上一轮跑过之后盘上已经是改名后的样子, 再跑一遍还能把漏网的挑出来。
 */
let dropped = 0
const cleaned = new Map()
for (const abs of files) {
  if (abs.endsWith('.css')) continue
  const rel = relative(ROOT, abs).replace(/\\/g, '/')
  if (RECORD_FILES.has(rel)) continue
  const renamed = changed.find((c) => c.file === rel)?.after ?? readFileSync(abs, 'utf8')
  const after = cleanClassAttributes(renamed, orphanBases)
  if (after !== renamed) {
    const countIn = (text) => {
      let n = 0
      for (const m of text.matchAll(/\bclass(?:Name)?\s*=\s*\{?\s*["'`]([^"'`]*)/g)) {
        for (const t of m[1].matchAll(/(^|\s+)(\S+)/g)) if (orphanBases.has(t[2])) n += 1
      }
      return n
    }
    dropped += countIn(renamed) - countIn(after)
    cleaned.set(rel, after)
    const c = changed.find((x) => x.file === rel)
    if (c) c.after = after
  }
}

if (WRITE) {
  for (const c of changed) writeFileSync(join(ROOT, c.file), c.after, 'utf8')
  for (const [rel, text] of cleaned) {
    if (!changed.some((c) => c.file === rel)) writeFileSync(join(ROOT, rel), text, 'utf8')
  }
}

console.log(`=== 改名映射 ${Object.keys(RENAMES).length} 条 ===`)
console.log(`命中 ${hits} 处, 改动 ${changed.length} 个文件${WRITE ? '' : ' (dry-run)'}`)
for (const c of changed) console.log('  ' + c.file)
console.log(`孤儿基础类 ${orphanBases.size} 个: ${[...orphanBases].join(', ')}`)
console.log(`摘掉孤儿基础类 ${dropped} 处${WRITE ? '' : ' (dry-run) 未写盘'}`)

// ── 自检 1: 旧名字必须 0 残留 ────────────────────────────────────────────
//   ⚠️ 用**改完之后**的内容查 (dry-run 时盘上还是旧名) ⇒ 否则 dry-run 永远红。
const finalOf = new Map(changed.map((c) => [c.file, c.after]))
for (const [rel, text] of cleaned) finalOf.set(rel, text)
const contentOf = (abs) => {
  const rel = relative(ROOT, abs).replace(/\\/g, '/')
  return finalOf.has(rel) ? finalOf.get(rel) : readFileSync(abs, 'utf8')
}

const leftovers = []
for (const abs of files) {
  const text = contentOf(abs)
  for (const oldName of Object.keys(RENAMES)) {
    if (text.includes(oldName)) {
      leftovers.push(`${relative(ROOT, abs).replace(/\\/g, '/')}: ${oldName}`)
    }
  }
}
if (leftovers.length) {
  console.error(`\n❌ 旧类名还有 ${leftovers.length} 处残留:`)
  for (const l of leftovers) console.error('  ' + l)
  process.exit(1)
}
console.log('\n✅ 旧类名全仓 0 残留')

// ── 自检 2: ⭐ 前缀口径 ──────────────────────────────────────────────────
//   e2e 里写 `.基础类` 这样的**前缀选择器**时, 改名后那个基础类已无规则
//   ⇒ 选择器永远匹配不到 ⇒ 浏览器级用例一直红。
//   ⇒ 改名后凡是"已无自己规则的基础类"还出现在 e2e 选择器里 ⇒ 报错退出。
const e2eFiles = files.filter((f) => f.replace(/\\/g, '/').includes('/e2e/'))
const e2eProblems = []
for (const abs of e2eFiles) {
  const text = contentOf(abs)
  for (const base of orphanBases) {
    const re = new RegExp(`\\.${esc(base)}(?![A-Za-z0-9_-])`, 'g')
    for (const m of text.matchAll(re)) {
      const ln = text.slice(0, m.index).split('\n').length
      e2eProblems.push(
        `${relative(ROOT, abs).replace(/\\/g, '/')}:${ln}  用 .${base} 做选择器 `
        + `(它改名后已无规则 ⇒ 选择器永远匹配不到)`,
      )
    }
  }
}
if (e2eProblems.length) {
  console.error(`\n❌ e2e 里有 ${e2eProblems.length} 处选择器指向已改名的类:`)
  for (const p of e2eProblems) console.error('  ' + p)
  process.exit(1)
}
console.log('✅ e2e 里没有指向已改名类的前缀选择器')
