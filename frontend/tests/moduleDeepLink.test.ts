/**
 * ============================================================
 * moduleDeepLink.test.ts — 深链解析守卫 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ⭐⭐ 为什么需要这个文件:
 *   新 IA 有三条互相牵制的规则 —— 模块归属、画布 vs 抽屉、深链折叠。
 *   它们一旦只活在 App.tsx 的 useCallback 里, 就**没法被单测钉住**:
 *   守卫只能去渲染整个 App, 而 App 要登录态、要一堆 store, 测不起;
 *   于是"docs 不该换画布"这类规则只能靠人工点, 改坏了也没人知道。
 *
 *   ⇒ 规则抽成**纯函数** shell/navigation.ts::resolveNavigation,
 *     本文件对 14 个 view id 逐个断言解析结果。
 *
 * ⭐⭐⭐ 本守卫必须能**自己红** —— 它断言的是"解析结果符合 IA 契约",
 *   不是"页面上长什么样"。而且它额外钉住一条**效果**性质:
 *
 *   ⭐ "抽屉 vs 画布"的判断**只能有一处** (shell/navigation.ts)。
 *     否则 resolveNavigation 就是一个**没人用的纯函数** ——
 *     它的单测全绿, 而 App 里另写了一套分支 ⇒ 守卫全绿但产品是坏的。
 *     (这正是"机制对了、效果错了"那一类静默失效。)
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { resolveNavigation } from '../src/shell/navigation'
import { VIEWS, type View, type Module } from '../src/views'

const SRC = join(__dirname, '..', 'src')

const ALL_VIEWS = Object.keys(VIEWS) as View[]

/** 递归收集 src 下的所有源码文件 (含 .ts/.tsx)。 */
function sourceFiles(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      out.push(...sourceFiles(full))
    } else if (/\.(ts|tsx)$/.test(entry)) {
      out.push(full)
    }
  }
  return out
}

/**
 * 剥掉块注释与行注释。
 *
 * ⭐ 与 shellClassGuard 同一纪律: 本仓库"凡是判断写进注释",
 *   于是注释里**提到**某个模式是正常写法。只扫原文会把注释当成规则 ⇒ 假红。
 *   守卫要判的是"**这条分支还在不在**", 不是"这个名字有没有被提起过"。
 */
function stripComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/[^\n]*/g, '$1')
}

const NAV_OWNER = join(SRC, 'shell', 'navigation.ts')

/** 所有"拿 nav 槽位跟 'drawer' 比"的代码位置 (排除纯函数本人)。 */
function drawerBranchSites(): string[] {
  const sites: string[] = []
  for (const file of sourceFiles(SRC)) {
    if (file === NAV_OWNER) continue
    const text = stripComments(readFileSync(file, 'utf8'))
    if (/\.nav\s*===?\s*['"]drawer['"]/.test(text) || /\bnav\s*===?\s*['"]drawer['"]/.test(text)) {
      sites.push(file.slice(SRC.length + 1))
    }
  }
  return sites
}

describe('resolveNavigation · 模块归属', () => {
  it('每个视图都解析到它自己声明的模块', () => {
    for (const v of ALL_VIEWS) {
      const declared = VIEWS[v].module
      for (const current of ['knowledge', 'workforce'] as Module[]) {
        const r = resolveNavigation(v, current)
        const expected = declared ?? current
        expect(r.module, `${v} 从 ${current} 出发解析到了 ${r.module}, 应为 ${expected}`).toBe(
          expected,
        )
      }
    }
  })

  it('⭐ 设置区视图**不切模块** (两模块共享的底部设置区)', () => {
    expect(resolveNavigation('extensions', 'workforce').module).toBe('workforce')
    expect(resolveNavigation('admin', 'knowledge').module).toBe('knowledge')
  })

  it('⭐ 有明确归属的视图**会切模块** (从虚拟员工跳到对话要回知识库)', () => {
    expect(resolveNavigation('chat', 'workforce').module).toBe('knowledge')
    expect(resolveNavigation('office', 'knowledge').module).toBe('workforce')
  })
})

describe('resolveNavigation · 画布 vs 抽屉', () => {
  it('⭐⭐ docs / graph 是抽屉型 —— 画布为 null, 开右抽屉', () => {
    const d = resolveNavigation('docs', 'knowledge')
    expect(d.canvas, 'docs 绝不能成为画布').toBeNull()
    expect(d.drawer).toBe('document')

    const g = resolveNavigation('graph', 'knowledge')
    expect(g.canvas, 'graph 绝不能成为画布').toBeNull()
    expect(g.drawer).toBe('graph')
  })

  it('⭐⭐ 解析结果里**永远不出现**抽屉型视图当画布 (对全部 14 个 view 机械核对)', () => {
    for (const v of ALL_VIEWS) {
      const r = resolveNavigation(v, 'knowledge')
      if (r.canvas === null) continue
      expect(
        VIEWS[r.canvas].nav,
        `${v} 解析出的画布 ${r.canvas} 是抽屉型视图 ⇒ 画布与抽屉混了`,
      ).not.toBe('drawer')
    }
  })

  it('非抽屉型视图一律: 画布 = 该视图, 不开抽屉', () => {
    for (const v of ALL_VIEWS) {
      if (VIEWS[v].nav === 'drawer') continue
      const r = resolveNavigation(v, 'knowledge')
      expect(r.canvas, `${v} 应成为画布`).toBe(v)
      expect(r.drawer, `${v} 不该开抽屉`).toBeNull()
    }
  })

  it('⭐ 文档抽屉带上 pendingDocId (引用来源点进来的那一份)', () => {
    const r = resolveNavigation('docs', 'knowledge', 'doc-42')
    expect(r.drawerPayload.docId).toBe('doc-42')
  })

  it('没有 pendingDocId 时载荷为空 (文档管理总表, 不是某一份)', () => {
    expect(resolveNavigation('docs', 'knowledge').drawerPayload.docId).toBeUndefined()
    expect(resolveNavigation('docs', 'knowledge', null).drawerPayload.docId).toBeUndefined()
  })

  it('图谱抽屉不带文档 id (载荷只属于文档抽屉)', () => {
    expect(resolveNavigation('graph', 'knowledge', 'doc-42').drawerPayload.docId).toBeUndefined()
  })
})

describe('resolveNavigation · 深链折叠', () => {
  it('⭐ tasks / dashboard 是画布深链 —— 画布仍是编排页/观测页, 由页签承载', () => {
    const t = resolveNavigation('tasks', 'workforce')
    expect(t.canvas).toBe('tasks')
    expect(t.drawer).toBeNull()
    expect(t.module).toBe('workforce')

    const d = resolveNavigation('dashboard', 'workforce')
    expect(d.canvas).toBe('dashboard')
    expect(d.module).toBe('workforce')
  })

  it('⭐ 深链视图**不会**退化成抽屉 (它们有独立的画布承载)', () => {
    for (const v of ['tasks', 'dashboard'] as View[]) {
      expect(resolveNavigation(v, 'workforce').drawer, `${v} 不该走抽屉`).toBeNull()
    }
  })
})

describe('⭐⭐ 单一主人: "抽屉 vs 画布"的判断只能有一处', () => {
  it('⭐ shell/navigation.ts 之外, 不许再有 nav==="drawer" 的分支', () => {
    const sites = drawerBranchSites()
    expect(
      sites,
      `这些文件里自己判断了"是不是抽屉型视图": ${sites.join(', ')} ——
       规则应当只有一个主人 (shell/navigation.ts)。否则 resolveNavigation 是个没人用的纯函数,
       它的单测全绿而 App 里跑的是另一套分支`,
    ).toEqual([])
  })

  it('⭐ App.tsx 走的就是这个纯函数 (不是另写一套)', () => {
    const appSrc = stripComments(readFileSync(join(SRC, 'App.tsx'), 'utf8'))
    expect(
      appSrc.includes('resolveNavigation'),
      'App.tsx 里没有调用 resolveNavigation ⇒ 导航规则的真实路径与被测函数脱节了',
    ).toBe(true)
  })
})
