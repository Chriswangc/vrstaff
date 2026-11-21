/**
 * ============================================================
 * uxv7ClassNameGuard.test.ts — 样式层不许再留 codemod 风格类名
 * ============================================================
 *
 * 批次 UX-v7 (2026-11-21) · 设计 §5 P2-1 收尾批 (c 类)。
 *
 * 守的性质:
 *   "**类名说得清它是什么**" —— 这一族的失败模式是**悄悄烂掉**:
 *   改名只改一半 (CSS 改了组件没改 ⇒ 样式失效; 组件改了 CSS 没改 ⇒ 死锚点)
 *   **都不会报错** —— 界面只是"没那么好看了", 没人知道。
 *   ⇒ 靠三条硬判据兜底:
 *     ① 旧名全仓 0 残留 (组件 / 样式 / 单测 / e2e / 守卫 / 注释);
 *     ② 新名在样式层**有规则**、在源码**有引用** (不是换个地方悬空);
 *     ③ 样式层带 `--` 的类名 = 一张**显式白名单** (逐条有理由),
 *        任何新增的机器串都会红 —— 这是"残留哈希样类名 = 0"的落法。
 *
 * ⭐⭐ 为什么按"批次"逐步收紧:
 *   UX-v7 分 7 批改名 (每批 ≤ 60 条、每批一个 commit)。
 *   守卫按**已落地的批次**断言: "已改的必须改干净, 没改的还没改" ——
 *   这样每批提交后 vitest 全量都是绿的, 而任何"改一半"当场就红。
 *
 * ⭐⭐ 为什么第 ③ 条用白名单而不是"猜哪些像机器名":
 *   codemod 的类名判据 (slug 能否拆成 缩写-值 对) 认不准:
 *   `employees-chief-shortcut-desc` 的头是 `db` (display:block),
 *   缩写表里没有它 ⇒ 判据说"这是人写的名字", 而它显然是机器串。
 *   ⇒ 白名单更硬: 多一条红, 少一条也红。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { RENAMES, KEEP_BASES } from '../scripts/dev/fe-ux-v7-classnames.mjs'

const FRONTEND = join(__dirname, '..')

/**
 * ⭐ 已落地的批次 (逐批 bump)。批次号见 scripts/dev/fe-ux-v7-classnames.mjs。
 * 7 = 全部落地 ⇒ 第 ③ 条 (白名单) 生效。
 */
const APPLIED_BATCHES = [1, 2, 3, 4, 5, 6, 7]

/**
 * 样式层允许存在的 `--` 类名 —— **逐条写清为什么它是人写的**。
 * ⭐ 任何**新增**的 `--` 类名 (尤其是 codemod 风格名) 都会撞这张表 ⇒ 红。
 */
const ALLOWED_DASH: Record<string, string> = {
  'content--composer':
    'shell.css · 消息坞底部的 CSS 变量挂点 (--msgdock-bottom), 名字说的是"哪个部件"',
  'dag-block-w--fit':
    'workforce.css · DAG 画布"适应"态的尺寸变量挂点 (--dag-fit-w/--dag-fit-h), "fit" 是词不是缩写',
  'obs-autonomy-readpolicy--blocked':
    'workforce.css · 自主运行读取策略的三种状态, blocked/ok/unknown 是状态词',
  'obs-autonomy-readpolicy--ok':
    'workforce.css · 同上',
  'obs-autonomy-readpolicy--unknown':
    'workforce.css · 同上',
  'page-empty--page':
    'tokens.css · 空态的两种尺寸档 (page/panel), 是词不是缩写',
  'page-empty--panel':
    'tokens.css · 同上',
  'side-panel--embedded':
    'chat.css · 侧栏面板的两种形态 (嵌入/独立), 是词不是缩写',
  'side-panel--standalone':
    'chat.css · 同上',
}

/* ── 工具 ────────────────────────────────────────────────────────── */

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === 'dist' || name === 'coverage') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const FRONTEND_FILES = walk(FRONTEND).filter((f) =>
  /\.(ts|tsx|css|html|md|mjs)$/.test(f),
)

/**
 * 改名**记录**本身不算"旧名残留":
 *   scripts/dev/fe-ux-v7-classnames.mjs —— 本批的对照表 (旧名 → 新名);
 *   scripts/dev/mutation_probe.mjs —— 变异探针 (它要把旧名**放回去**才能证明守卫会红);
 *   以及历次批次的改名记录 (UX-v5 / UX-v6 P3)。
 * ⇒ 把它们算成残留 = 守卫永远红 = 判据失明。
 */
const RENAME_RECORDS = [
  'scripts/dev/fe-ux-v7-classnames.mjs',
  'scripts/dev/fe-ux-v7-rename-classnames.mjs',
  'scripts/dev/rename_snapshot_classes.mjs',
  'scripts/dev/fe-ux-v6-rename-b-group.mjs',
  'scripts/dev/fe-ux-v6-patch-c-group.mjs',
  'scripts/dev/mutation_probe.mjs',
  'tests/snapshotClassRename.test.ts',
  'tests/uxv7ClassNameGuard.test.ts',
]
const SOURCE_FILES = FRONTEND_FILES.filter(
  (f) => !RENAME_RECORDS.some((r) => f.replace(/\\/g, '/').endsWith(r)),
)

const CSS_FILES = FRONTEND_FILES.filter((f) => f.endsWith('.css'))
const CSS_BLOB = CSS_FILES.map((f) => readFileSync(f, 'utf8')).join('\n')
const TS_BLOB = FRONTEND_FILES.filter((f) => /\.(ts|tsx)$/.test(f))
  .map((f) => readFileSync(f, 'utf8')).join('\n')

/** 样式层里出现的类名 → 住在哪些 css 文件 (按规则头抓)。 */
function classOwners(): Map<string, string[]> {
  const owners = new Map<string, string[]>()
  for (const f of CSS_FILES) {
    const rel = relative(FRONTEND, f).replace(/\\/g, '/')
    const css = readFileSync(f, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
    for (const m of css.matchAll(/([^{}]+)\{/g)) {
      for (const c of m[1].matchAll(/\.(-?[A-Za-z_][A-Za-z0-9_-]*)/g)) {
        const name = c[1]
        if (!owners.has(name)) owners.set(name, [])
        if (!owners.get(name)!.includes(rel)) owners.get(name)!.push(rel)
      }
    }
  }
  return owners
}

const OWNERS = classOwners()

/**
 * 样式层里**活着**的带 `--` 的类名集合 (只认规则头, 不认注释)。
 * ⭐ 只认规则头: 注释里提到某条**已删**的规则 (UX-v4 的死规则清单) 不是活类名。
 */
function dashClasses(): Set<string> {
  const out = new Set<string>()
  for (const f of CSS_FILES) {
    const css = readFileSync(f, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
    for (const m of css.matchAll(/([^{}]+)\{/g)) {
      for (const c of m[1].matchAll(/\.([A-Za-z0-9_-]*--[A-Za-z0-9_-]+)/g)) out.add(c[1])
    }
  }
  return out
}

/** 本批已落地的条目。 */
const APPLIED = RENAMES.filter((r) => APPLIED_BATCHES.includes(r.b))
/** 本批尚未落地的条目。 */
const PENDING = RENAMES.filter((r) => !APPLIED_BATCHES.includes(r.b))

/**
 * codemod 的基类 (`base--slug` 的 base) —— 改完应当从 className 里摘掉。
 * ⭐ 只算**已落地批次**的基类: 还没改的批次, 它的基类此刻仍在 className 里 (正常)。
 */
const BASES = new Set<string>()
for (const r of APPLIED) {
  const i = r.old.indexOf('--')
  if (i > 0) BASES.add(r.old.slice(0, i))
}
const DROP_BASES = new Set([...BASES].filter((b) => !KEEP_BASES.has(b)))

describe('⭐⭐⭐ UX-v7 · c 类类名改名 (设计 §5 P2-1 收尾批)', () => {
  it('⭐⭐ 扫描器本身有效: 它认得出带 -- 的类名, 也认得出语义名', () => {
    const sample = '.probe-snap--d-flex-g-8 { display: flex } .chat-window { color: red }'
    const found = [...sample.matchAll(/\.([A-Za-z0-9_-]+--[A-Za-z0-9_-]+)/g)].map((m) => m[1])
    expect(found).toEqual(['probe-snap--d-flex-g-8'])
    expect(dashClasses().size).toBeGreaterThan(0)
  })

  it('⭐⭐⭐ 已落地的条目: 旧名全仓 0 残留 (组件 / 样式 / 单测 / e2e / 守卫 / 注释)', () => {
    // ⭐⭐ 必须按**类名边界**判, 不能用 includes:
    //   `stat-number--fs-xs` 是 `employees-workspace-action-steps` 的**前缀** ——
    //   用 includes 的话, employees.css 里那条还没改的长名会被误报成"旧名残留"
    //   (2026-11-21 实测踩到: 批次 B2 改完 stat-number--fs-xs 后守卫假红)。
    //   边界里连 `-` 一起算 ⇒ 前缀名不会命中长名; 而 CSS 选择器 `.old` / 字符串
    //   `"old"` 仍然命中 (前面是 `.` / 引号, 不是类名字符)。
    const leftovers: string[] = []
    for (const abs of SOURCE_FILES) {
      const text = readFileSync(abs, 'utf8')
      for (const { old } of APPLIED) {
        const re = new RegExp(`(?<![A-Za-z0-9_-])${old.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_-])`)
        if (re.test(text)) {
          leftovers.push(`${relative(FRONTEND, abs).replace(/\\/g, '/')}: ${old}`)
        }
      }
    }
    expect(
      leftovers,
      `这 ${leftovers.length} 处还在用旧类名 ⇒ 改名只改了一半(样式悄悄失效):\n  ${leftovers.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐⭐ 已落地的条目: 新名在样式层有规则、在源码有引用 (不是换个地方悬空)', () => {
    const problems: string[] = []
    for (const { old, new: next } of APPLIED) {
      const ruleRe = new RegExp(`\\.${next}(?![A-Za-z0-9_-])`)
      if (!ruleRe.test(CSS_BLOB)) problems.push(`${next} (← ${old}): 样式层没有规则`)
      const useRe = new RegExp(`(?<![A-Za-z0-9_-])${next}(?![A-Za-z0-9_-])`)
      if (!useRe.test(TS_BLOB)) problems.push(`${next} (← ${old}): 源码里没人用`)
    }
    expect(problems, problems.join('\n')).toEqual([])
  })

  it('⭐⭐ 已落地的条目: 新名只住在一个视图文件里 (同名规则分两处 = 两处真相源)', () => {
    const problems: string[] = []
    for (const { old, new: next } of APPLIED) {
      const files = OWNERS.get(next) ?? []
      if (files.length !== 1) {
        problems.push(`${next} (← ${old}): 住在 ${files.length} 个文件里 ⇒ ${files.join(' + ')}`)
      }
    }
    expect(problems, problems.join('\n')).toEqual([])
  })

  it('⭐⭐⭐ e2e 的类选择器不得指向已改名的类或已摘掉的基类 (2026-11-20 真实事故)', () => {
    // 事故原文: e2e 写的是**前缀选择器** `.docperm-box-p`, 指向旧类名的前半截 ⇒
    // 完整旧名查不到它, 守卫绿灯, 浏览器级用例却一直红。
    const dead = new Map<string, string>()
    for (const { old } of APPLIED) {
      dead.set(old, old)
      const base = old.slice(0, old.indexOf('--'))
      if (base && !KEEP_BASES.has(base) && !OWNERS.has(base)) dead.set(base, `${old} 的基类`)
    }
    expect(
      dead.size,
      '死类名一个都没算出来 ⇒ 这条守卫的判据失效了(守卫会假绿)',
    ).toBeGreaterThan(0)

    const problems: string[] = []
    const e2eFiles = FRONTEND_FILES.filter((f) => f.replace(/\\/g, '/').includes('/e2e/'))
    for (const abs of e2eFiles) {
      const text = readFileSync(abs, 'utf8')
      for (const [name, why] of dead) {
        const re = new RegExp(`\\.${name}(?![A-Za-z0-9_-])`, 'g')
        if (re.test(text)) {
          problems.push(
            `${relative(FRONTEND, abs).replace(/\\/g, '/')}: 用 .${name} 做选择器 `
              + `(它是 ${why}, 改名后已无规则 ⇒ 选择器永远匹配不到)`,
          )
        }
      }
    }
    expect(
      problems,
      `e2e 里有 ${problems.length} 处选择器指向已改名的类 ⇒ 浏览器级用例会一直红:\n  ${problems.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐ 已摘掉的基类不许留在 className / 断言里 (它没有规则 ⇒ 是死锚点)', () => {
    // ⭐⭐ 判据分两处:
    //   ① 组件里的 className 字面量;
    //   ② **测试/e2e 里以 className 属性形式出现的选择器** ——
    //      2026-11-21 实测踩到: tests/uxv4DesignItems.test.ts 里用
    //      **编排页工具条那个基类**做前缀选择器, 还有一条以
    //      **观测页工具条那个基类**开头的正则 ——
    //      它们指的是 codemod 的**基类**; 基类被摘掉后这两个断言**永远匹配不到**
    //      (而旧名 0 残留的守卫查不出来: 它查的是完整旧名, 不是基类)。
    //      ⚠️ 本文件自己也在注释里举这两个例子 ⇒ 扫描时必须排除本文件。
    const problems: string[] = []
    for (const abs of FRONTEND_FILES.filter((f) => /\.(ts|tsx)$/.test(f))) {
      const rel = relative(FRONTEND, abs).replace(/\\/g, '/')
      const text = readFileSync(abs, 'utf8')
      for (const m of text.matchAll(/className\s*=\s*(["'`])([^"'`]*)\1/g)) {
        for (const tok of m[2].split(/\s+/)) {
          if (DROP_BASES.has(tok)) problems.push(`${rel}: .${tok}  (className 列表)`)
        }
      }
      // 测试/e2e 里以 className 属性形式出现的选择器 (断言用的字面量)
      if (/^(tests|e2e)[\\/]/.test(rel) && rel !== 'tests/uxv7ClassNameGuard.test.ts') {
        for (const m of text.matchAll(/className="([^"]*)"/g)) {
          for (const tok of m[1].split(/\s+/)) {
            if (DROP_BASES.has(tok)) problems.push(`${rel}: .${tok}  (断言里的选择器)`)
          }
        }
      }
    }
    expect(
      problems,
      `这些基类还在 className / 断言里 ⇒ 它们**没有规则**(只是 codemod 的命名空间锚点),\n`
        + `  留着就是"有类名无规则"的孤儿类名; 断言里指着它 ⇒ 那个断言永远匹配不到:\n`
        + `  ${problems.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐ 尚未落地的条目: 旧名仍在样式层 (批次没落地就想跳过?)', () => {
    const problems: string[] = []
    for (const { old } of PENDING) {
      if (!new RegExp(`\\.${old}(?![A-Za-z0-9_-])`).test(CSS_BLOB)) {
        problems.push(`${old}: 样式层里已经没有它了, 但批次还没落地 ⇒ 对照表与代码不一致`)
      }
    }
    expect(problems, problems.join('\n')).toEqual([])
  })

  it('⭐⭐⭐ 样式层带 -- 的类名 = 显式白名单 (残留哈希样类名 = 0)', () => {
    if (APPLIED_BATCHES.length < 7) {
      // 批次没走完 ⇒ 机器串还在 ⇒ 这条只验白名单本身是有效的, 不验存量。
      expect(Object.keys(ALLOWED_DASH).length).toBeGreaterThan(0)
      return
    }
    const current = dashClasses()
    const unexpected = [...current].filter((c) => !(c in ALLOWED_DASH))
    const missing = Object.keys(ALLOWED_DASH).filter((c) => !current.has(c))
    expect(
      unexpected,
      `样式层里有 ${unexpected.length} 条带 -- 的类名不在白名单里 ⇒ 又长出机器串了:\n`
        + `  ${unexpected.join('\n  ')}`,
    ).toEqual([])
    expect(
      missing,
      `白名单里的类名不见了 (被改名了?) ⇒ 白名单要跟着改:\n  ${missing.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐ 白名单每条都要有理由 (空理由 = 无效登记)', () => {
    const empty = Object.entries(ALLOWED_DASH)
      .filter(([, reason]) => !reason || reason.trim().length < 8)
      .map(([name]) => name)
    expect(empty, '这些白名单条目没写理由').toEqual([])
  })
})
