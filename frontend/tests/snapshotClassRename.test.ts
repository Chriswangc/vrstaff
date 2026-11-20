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
  'tp-block-w--w-16-h-16-br-50pct-bg-brand-soft-c-brand-text-fs-108av8': 'tp-step-dot',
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
 * 三处**改名记录**本身不算"旧名残留":
 *   ① scripts/dev/rename_snapshot_classes.mjs —— 改名对照表;
 *   ② scripts/dev/mutation_probe.mjs —— 变异探针(它要把旧名**放回去**
 *      才能证明守卫会红 ⇒ 旧名出现在那里是**故意的**);
 *   ③ 本文件 —— 守卫自己的对照表。
 * ⇒ 把它们算成残留 = 守卫永远红 = 判据失明。
 */
const RENAME_RECORDS = [
  RENAME_SCRIPT,
  'scripts/dev/mutation_probe.mjs',
  'tests/snapshotClassRename.test.ts',
]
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

describe('⭐⭐ 语义类名改名 (设计 P2-1)', () => {
  it('⭐⭐⭐ 19 条旧类名全仓 0 残留 (组件 / 单测 / e2e / 守卫)', () => {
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

  it('⭐⭐⭐ 19 条新类名在样式层有规则、在源码有引用 (不是换个地方悬空)', () => {
    const problems: string[] = []
    for (const [oldName, newName] of Object.entries(RENAMES)) {
      if (!CSS_BLOB.includes(`.${newName}`)) problems.push(`${newName}: 样式层没有规则`)
      if (!TS_BLOB.includes(newName)) problems.push(`${newName}: 源码里没人用`)
    }
    expect(problems, problems.join('\n')).toEqual([])
  })

  it('⭐⭐ 改名脚本在 (改名记录可查), 且表里就是这 19 条', () => {
    const script = readFileSync(join(FRONTEND, RENAME_SCRIPT), 'utf8')
    for (const [oldName, newName] of Object.entries(RENAMES)) {
      expect(script.includes(oldName), `改名脚本里没有 ${oldName}`).toBe(true)
      expect(script.includes(newName), `改名脚本里没有 ${newName}`).toBe(true)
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

  it('⭐⭐⭐ 快照类名的存量不许再涨 (改名前 402, 本批语义化 19 条 ⇒ 383)', () => {
    const current = snapshotClassCount()
    expect(
      current,
      `样式层里带 -- 的快照类名现在有 ${current} 条 (基线 402, 本批语义化 19 条 ⇒ 383) `
        + `⇒ 又新增了 ⇒ 新代码必须走语义名, 不许再借 codemod 快照名。`,
    ).toBeLessThanOrEqual(383)
  })

  it('⭐ 扫描器本身有效: 它认得出带 -- 的快照类名', () => {
    expect(snapshotClassCount()).toBeGreaterThan(100)
    expect(CSS_BLOB).toMatch(/\.chat-empty-welcome\s*\{/)
  })
})
