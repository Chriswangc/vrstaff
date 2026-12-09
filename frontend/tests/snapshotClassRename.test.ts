/**
 * ============================================================
 * snapshotClassRename.test.ts — 语义类名改名 (设计 P2-1)
 * ============================================================
 *
 * 守的性质 (2026-11-20 批次 UX-v5 · 设计 P2-1):
 *   "**类名说得清它是什么**" —— 这一族的失败模式是**改名改一半**:
 *   CSS 里改了、组件里没改 (样式悄悄失效), 或者组件里改了、CSS 里没改
 *   (类名变成死锚点)。两种都**不报错** —— 界面只是"没那么好看了"。
 *
 * ⭐⭐ 三条口径:
 *   ① 19 条旧类名**全仓 0 残留** (含组件 / 单测 / e2e / 守卫);
 *   ② 19 条新类名**在样式层有规则、在源码有引用** (不是换个地方悬空);
 *   ③ **快照类名的总数不许再涨** —— 剩下的 61 条带哈希后缀的
 *      "机器快照"是历史债, 但**不许继续借**: 每次新增都必须走语义名。
 *
 * ⭐ 为什么搜索要**排除改名脚本自己**:
 *   scripts/dev/rename_snapshot_classes.mjs 里存着"旧名 → 新名"的对照表 ——
 *   那正是**改名记录**, 不是"旧名还在用"。把它算成残留 = 守卫永远红。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = join(__dirname, '..')
/** 改名记录本身 (旧名 → 新名的对照表) —— 不算"旧名残留"。 */
const RENAME_SCRIPT = 'scripts/dev/rename_snapshot_classes.mjs'

/** 19 条旧 → 新 (与 scripts/dev/rename_snapshot_classes.mjs 的表一致)。 */
const RENAMES: Record<string, string> = {
  'chat-block--d-flex-ai-center-g-4-mt-12-pt-10-bdt-1px-solid-v-1wqz9p': 'chat-actions-bar',
  'chat-block-fx-2--fx-1-d-flex-ai-center-jc-fs-p-24px-maw-chat-max-width-m-0-auto-w-full':
    'chat-empty-welcome',
  'chat-block-fs2--fs2-0-p-12px-24px-20px-maw-chat-max-width-w-full-1u4djz': 'chat-composer',
  'chat-block-pos--pos-abs-l-0-r-0-b-full-h-24-pe-none-bg-linear-gr-1wqqhb': 'chat-composer-fade',
  'chat-block-fs2-2--fs2-0-maw-chat-max-width-w-full-m-0-auto-p-8px-2-cotjoy': 'chat-error-banner',
  'chat-block-fs2-3--fs2-0-maw-chat-max-width-w-full-m-0-auto-p-12px--xkks60': 'chat-stopped-banner',
  // ⭐ 2026-12-09 视觉重构 (批次 1a): 下面三条**不再登记** ——
  //   tp-step-dot / chat-progress-track / chat-progress-caption 是旧思考面板
  //   「静态时间线」的圆点、进度条轨道与说明文字; 后端**永不下发**驱动它们的键
  //   ⇒ 它们连同 CSS 规则一起删除了。样式层没有规则、源码没有引用 ⇒ 登记在这里
  //   只会让「新名必须有规则 + 有引用」那条判据指着一批不存在的类名报红。
  //   ⚠️ 代价: 三个旧机器名的「0 残留」覆盖随之消失 (与 UX-v7 表同口径, 已确认接受)。
  //   (改名记录脚本里保留原样 —— 那是历史记录, 不是"旧名还在用"。)
  'eab-block-fs--fs-sm-fw-500-c-primary-mw-0-ov-hidden-tov-ellips-f0jyex': 'eab-item-title',
  'chief-block-d-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-sp-8siquq': 'chief-card-grid',
  'chief-block-d--d-flex-ai-center-g-space-4-p-space-5-bg-bg-subtl-1kq63g': 'chief-card-head',
  'roster-box-lh--fs-sm-c-secondary-lh-1d6-mh-40': 'roster-summary',
  'chief-box-m-2--m-var-space-2-0-0-fs-sm-c-secondary-lh-1d6': 'chief-subtitle',
  'chief-box-mt--mt-space-1-fs-sm-c-secondary-lh-1d6': 'chief-meta',
  'panel-hover--d-flex-ai-center-jc-between-g-space-2-p-var-spac-bzo9rj': 'panel-row',
  'panel-hover--d-flex-fd-col-ai-stretch-ta-left-g-space-3-p-spa-1u7g4m': 'panel-stack',
  'panel-hover--d-flex-fd-col-ai-stretch-ta-left-g-space-3-p-spa-1h5b4x': 'panel-stack-accent',
  'doc-block--d-flex-ai-center-g-space-4-fw2-wrap-p-10px-12px--bokee4': 'doc-toolbar',
  'docperm-box-p--p-12-bg-bg-hover-br-radius-lg-bd-1px-solid-var-b-1kheq5': 'docperm-panel',
  'obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3': 'obs-metric-card',

  // ─────────── UX-v6 P3 (B 组): 机器快照名 32 + 名实不符 32 ───────────
  // 与 scripts/dev/fe-ux-v6-rename-b-group.mjs 的表一致。
  'brand-block--d-inline-flex-ai-center-jc-center-w-64-h-64-br-r-1u4e1e': 'brand-mark-box',
  'code-block--d-flex-fd-col-mh-0-bg-code-bg-bd-1px-solid-var-c-1djqe5': 'admin-code-panel',
  'code-block-ai--d-flex-ai-center-g-space-2-p-6px-12px-bdb-1px-so-z1x52e': 'admin-code-head',
  'code-block-m--m-0-p-10px-12px-ov-auto-ff-font-mono-fs-12-lh-1d-ihjg7p': 'admin-code-body',
  'err-box--m-space-6-p-space-6-bg-bg-canvas-bd-1px-solid-va-lf5kq4': 'admin-error-panel',
  'err-box-p--p-6px-12px-bd-1px-solid-var-border-default-bg-bg-1x7rys': 'admin-error-notice',
  'login-box--w-380-p-40px-32px-bg-bg-canvas-bd-1px-solid-var--1pye1k': 'admin-login-card',
  'usrm-text-c--c-muted-fs-12': 'admin-user-hint',
  'skeleton--w-160-h-16-br-4': 'app-skeleton-bar',
  'chat-box-fw--fs-xs-fw-600-c-muted-ls-0d4-mb-6': 'chat-bubble-footnote',
  'eab-block--d-flex-fd-col-g-space-2-p-space-3-mb-space-3-bg--bi0088': 'chat-employee-activity-panel',
  'eab-row-ff-2--ff-font-mono-c-secondary-ov-hidden-tov-ellipsis--guf1rf': 'chat-employee-activity-meta',
  'side-block-p--p-12px-12px-8px-bdb-1px-solid-var-border-subtle--1yhvku': 'chat-side-section',
  'side-row-fx--fx-1-ov-auto': 'chat-side-scroll-list',
  'tp-box-p--p-4px-0-fs-12': 'chat-progress-item',
  'rail-block-d--d-flex-ai-center-g-8-mh-24-cur-pointer-us-none-b-125hxl': 'chat-rail-item',
  'handoff-box--m-12px-0-4px-p-14px-16px-br-radius-xl-tr-backgro-9x5l8s': 'chat-handoff-card',
  'handoff-text--fs-base-lh-1d9-c-secondary': 'chat-handoff-text',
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
  'dash-row--fx-1-c-primary-fs-base-ov-hidden-tov-ellipsis-ws-nowrap': 'workforce-dashboard-row',
  // ⭐ 2026-12-05 切片 1 (SPEC 决策 60): DAG 编排画布整块删除 ⇒
  //   它的两条改名 (workforce-dag-canvas / workforce-dag-node-dot) 随之失效 ——
  //   样式层没有规则、源码没有引用 ⇒ 不再登记在本表 (改名记录脚本里保留原样)。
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

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === 'dist') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const FILES = walk(FRONTEND).filter((f) =>
  /\.(ts|tsx|css|html|md|mjs)$/.test(f),
)
/**
 * 四处**改名记录**本身不算"旧名残留":
 *   ① scripts/dev/rename_snapshot_classes.mjs —— UX-v5 的改名对照表;
 *   ② scripts/dev/fe-ux-v6-rename-b-group.mjs —— UX-v6 P3 的改名对照表;
 *   ③ scripts/dev/fe-ux-v6-patch-c-group.mjs —— C 组脚本的注释里点名了 3 个
 *      **因为声明改动而失去名实相符**的类名 (它们因此被 P3 改名) ⇒ 那 3 个名字
 *      出现的地方是**改名记录**, 不是"旧名还在用";
 *   ④ scripts/dev/mutation_probe.mjs —— 变异探针(它要把旧名**放回去**
 *      才能证明守卫会红 ⇒ 旧名出现在那里是**故意的**);
 *   ⑤ 本文件 —— 守卫自己的对照表。
 * ⇒ 把它们算成残留 = 守卫永远红 = 判据失明。
 *
 * ⭐⭐ 这条排除**必须有**: 改名脚本会把对照表里的旧名一起替换掉 ⇒
 *   对照表变成"新名 → 新名"(身份映射) ⇒ 守卫的"旧名 0 残留"变成在查新名
 *   ⇒ 永远红。2026-11-20 踩过这个坑。
 */
const RENAME_RECORDS = [
  RENAME_SCRIPT,
  'scripts/dev/fe-ux-v6-rename-b-group.mjs',
  'scripts/dev/fe-ux-v6-patch-c-group.mjs',
  'scripts/dev/mutation_probe.mjs',
  'tests/snapshotClassRename.test.ts',
]
/** 改名记录脚本 (改名对照表住在这些文件里)。 */
const RENAME_SCRIPTS = [RENAME_SCRIPT, 'scripts/dev/fe-ux-v6-rename-b-group.mjs']
const SRC_FILES = FILES.filter(
  (f) => !RENAME_RECORDS.some((r) => f.replace(/\\/g, '/').endsWith(r)),
)

const CSS_BLOB = FILES.filter((f) => f.endsWith('.css'))
  .map((f) => readFileSync(f, 'utf8'))
  .join('\n')
const TS_BLOB = FILES.filter((f) => /\.(ts|tsx)$/.test(f))
  .map((f) => readFileSync(f, 'utf8'))
  .join('\n')

/**
 * 样式层里"codemod 快照类名"的存量 —— 也就是带 `--` 的那些。
 *
 * ⭐ 为什么用"带 `--` 的类名总数"当预算, 而不是"带哈希后缀的个数":
 *   哈希后缀**认不准** —— codemod 的哈希是 6 位 base36, 与
 *   `-ai-center` / `-ta-center` 这类正常词尾在名字里长得一模一样,
 *   而不同版本的 codemod 用的截断长度还不同 ⇒ 靠名字猜哈希会误判。
 *   ⇒ 用"带 `--` 的类名总数"当预算: 语义化改名会**让这个数下降**
 *   (本批 19 条), 而新增一个 codemod 快照名会让它**上升** ——
 *   方向明确, 判据不会失明。
 */
function snapshotClassCount(): number {
  const set = new Set<string>()
  for (const m of CSS_BLOB.matchAll(/\.([A-Za-z0-9_-]+--[A-Za-z0-9_-]+)/g)) set.add(m[1])
  return set.size
}

describe('⭐⭐ 语义类名改名 (设计 P2-1 + UX-v6 P3)', () => {
  it('⭐⭐⭐ 全部旧类名 (UX-v5 19 + UX-v6 P3 64 = 83) 全仓 0 残留 (组件 / 单测 / e2e / 守卫)', () => {
    const leftovers: string[] = []
    for (const abs of SRC_FILES) {
      const text = readFileSync(abs, 'utf8')
      for (const oldName of Object.keys(RENAMES)) {
        if (text.includes(oldName)) {
          leftovers.push(`${relative(FRONTEND, abs).replace(/\\/g, '/')}: ${oldName}`)
        }
      }
    }
    expect(
      leftovers,
      `这 ${leftovers.length} 处还在用旧类名 ⇒ 改名只改了一半(样式悄悄失效):\n  ${leftovers.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐⭐ 全部新类名在样式层有规则、在源码有引用 (不是换个地方悬空)', () => {
    const problems: string[] = []
    for (const [oldName, newName] of Object.entries(RENAMES)) {
      // ⚠️ 必须按**类名边界**判, 不能用 includes:
      //   `.employees-chief-grid-row-x` 里**包含** `.employees-chief-grid-row`
      //   ⇒ 用 includes 的话, "规则被改成了别的名字"这种半改名**查不出来**。
      const ruleRe = new RegExp(`\\.${newName}(?![A-Za-z0-9_-])`)
      if (!ruleRe.test(CSS_BLOB)) problems.push(`${newName}: 样式层没有规则`)
      const useRe = new RegExp(`(?<![A-Za-z0-9_-])${newName}(?![A-Za-z0-9_-])`)
      if (!useRe.test(TS_BLOB)) problems.push(`${newName}: 源码里没人用`)
    }
    expect(problems, problems.join('\n')).toEqual([])
  })

  it('⭐⭐ 改名脚本在 (改名记录可查), 且表里就是这些条', () => {
    // ⚠️ UX-v6 P3 起改名记录住在**两个**脚本里 (UX-v5 的 19 条 + P3 的 64 条)
    //   ⇒ 判据改成"这一对名字至少出现在其中一个脚本里"。
    const scripts = RENAME_SCRIPTS.map((p) => readFileSync(join(FRONTEND, p), 'utf8'))
    for (const [oldName, newName] of Object.entries(RENAMES)) {
      const found = scripts.some((s) => s.includes(oldName) && s.includes(newName))
      expect(found, `改名脚本里没有 ${oldName} → ${newName} 这一对`).toBe(true)
    }
  })

  it('⭐⭐⭐ e2e 的类选择器不得指向已改名的类 (2026-11-20 真实事故)', () => {
    // ⭐⭐ 为什么单开一条: 上面那条"0 残留"查的是**完整旧名**,
    //   而 e2e 里写的是**前缀选择器** —— 例如 `locator('.docperm-box-p')`
    //   指向的是旧类名 docperm-box-p--p-12-… 的**前半截** ⇒ 完整旧名查不到它,
    //   于是"0 残留"绿灯, 浏览器级用例却从改名那批起一直红。
    //   ⇒ 这里查 e2e 目录里出现的类选择器: 凡是**改名后已无自己规则**的
    //     基础类, 都不许再出现在 e2e 的选择器里。
    const deadBases = new Map<string, string>()
    for (const oldName of Object.keys(RENAMES)) {
      const base = oldName.slice(0, oldName.indexOf('--'))
      // base 仍**有自己的规则** ⇒ 它是合法的公共类(如 panel-hover), 不拦
      if (new RegExp(`\\.${base}(?![A-Za-z0-9_-])`).test(CSS_BLOB)) continue
      deadBases.set(base, oldName)
    }
    expect(
      deadBases.size,
      '死基础类一个都没算出来 ⇒ 这条守卫的判据失效了(守卫会假绿)',
    ).toBeGreaterThan(0)

    const problems: string[] = []
    const e2eFiles = FILES.filter((f) => f.replace(/\\/g, '/').includes('/e2e/'))
    for (const abs of e2eFiles) {
      const text = readFileSync(abs, 'utf8')
      for (const [base, oldName] of deadBases) {
        const re = new RegExp(`\\.${base}(?![A-Za-z0-9_-])`, 'g')
        if (re.test(text)) {
          problems.push(
            `${relative(FRONTEND, abs).replace(/\\/g, '/')}: 用 .${base} 做选择器 `
              + `(它是 ${oldName} 的基础类, 改名后已无规则 ⇒ 选择器永远匹配不到)`,
          )
        }
      }
    }
    expect(
      problems,
      `e2e 里有 ${problems.length} 处选择器指向已改名的类 ⇒ 浏览器级用例会一直红:\n  ${problems.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐⭐ 快照类名的存量不许再涨 (改名前 402 → UX-v5 19 条 ⇒ 383 → UX-v6 P3 64 条 ⇒ 319 → UX-v7 B1 47 ⇒ 272 → B2 33 ⇒ 239 → B3 38 ⇒ 201 → B4 40 ⇒ 161 → B5 59 ⇒ 102 → B6 45 ⇒ 57 → B7 44 ⇒ 13)', () => {
    const current = snapshotClassCount()
    expect(
      current,
      `样式层里带 -- 的快照类名现在有 ${current} 条 (基线 402, UX-v5 语义化 19 条 ⇒ 383, `
        + `UX-v6 P3 再语义化 64 条 ⇒ 319, UX-v7 B1 47 ⇒ 272, B2 33 ⇒ 239, `
        + `B3 38 ⇒ 201, B4 40 ⇒ 161, B5 59 ⇒ 102, B6 45 ⇒ 57, B7 44 ⇒ 13) `
        + `⇒ 又新增了 ⇒ 新代码必须走语义名, 不许再借 codemod 快照名。`,
    ).toBeLessThanOrEqual(13)
  })

  it('⭐ 扫描器本身有效: 它认得出带 -- 的快照类名', () => {
    // ⭐⭐ 存量在 UX-v7 逐批下降 (319 → 57) ⇒ 不能再拿"总数 > 100"当自检 ——
    //   那是**预算**, 不是自检; 预算挪到上面那条用例里量了。
    // ⇒ 自检改成拿**样本**验: 扫描器认得出带 -- 的类名。
    const sample = '.probe-snap--d-flex-g-8 { display: flex }'
    const found = [...new Set([...sample.matchAll(/\.([A-Za-z0-9_-]+--[A-Za-z0-9_-]+)/g)].map((m) => m[1]))]
    expect(found).toEqual(['probe-snap--d-flex-g-8'])
    expect(CSS_BLOB).toMatch(/\.chat-empty-welcome\s*\{/)
  })
})
