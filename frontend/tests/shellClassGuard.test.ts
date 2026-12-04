/**
 * ============================================================
 * shellClassGuard.test.ts — 外壳类名契约守卫
 * ============================================================
 *
 * 守的性质 (2026-10-29 浏览器级回归实测缺陷):
 *   品牌重塑(2026-10-26)把外壳换成了 TopNav + StationRail + MessageDock,
 *   **删掉了旧 LeftNav**。而 office.css 里"沉浸态藏外壳"那条规则仍然写着
 *   `.shell-sider` + `.shell-topbar`:
 *     · `.shell-sider`  = 旧 LeftNav 的类, **文件已删** ⇒ 选择器匹配不到任何东西
 *     · `.shell-topbar` = 现在是**页级** TopBar, 不是全局顶栏
 *   ⇒ 沉浸态下: 全局顶栏仍在、工位栏仍在, 只有页级标题条被藏。
 *   **"藏起外壳"这件事根本没发生**, 而页面照常渲染 —— **没有任何报错**。
 *   (实测: body 上有 office-immersive 类, 但 .topnav 与 .station-rail
 *    仍 display:block / display:flex。)
 *
 * ⭐⭐ 为什么它能活这么久:
 *   CSS 匹配不到就是匹配不到 —— **不报错、不告警、不变红**。
 *   而当时的守卫(officeFullscreen.test.tsx)只断言"body 上有那个类",
 *   **从不断言"外壳真的不见了"** ⇒ 守的是**机制**, 不是**效果**。
 *   这正是本文件要补的洞: 把"选择器指向的类名**真实存在且真的被渲染**"
 *   变成机械比对。
 *
 * 两条守的性质:
 *   1. ⭐ 沉浸态的选择器必须命中**当前**外壳的真实类名
 *      (station-rail / topnav-shell / shell-topbar), 且**不许**残留
 *      已删除组件的类名 (.shell-sider 等)。
 *   2. ⭐ 这些类名必须真的被组件用上 —— 否则"选择器写对了但组件没这个类"
 *      又是另一种静默失效。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const OFFICE_CSS = readFileSync(join(SRC, 'styles', 'office.css'), 'utf8')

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

const ALL_SOURCES = sourceFiles(SRC).map((f) => ({ path: f, text: readFileSync(f, 'utf-8') }))

/**
 * 剥掉 CSS 注释。
 *
 * ⭐ 为什么必须剥: 本仓库的纪律是"凡是'这里为什么这么写'的判断, 写进注释",
 * 于是注释里**提到**某个类名是正常写法。只扫原文会把注释也当成规则 ⇒ 假红。
 * 守卫要判的是"**这条规则还在不在**", 不是"这个名字有没有被提起过"。
 */
function stripCssComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

/** 某个类名是否在**组件源码**里被真的用上 (className="..." 或 className={...})。 */
function classIsUsed(className: string): boolean {
  return ALL_SOURCES.some((f) => f.text.includes(className))
}

/** 取出 office.css 里那条 body.office-immersive 规则的选择器部分。 */
function immersiveSelectors(): string[] {
  const block = stripCssComments(OFFICE_CSS).match(
    /body\.office-immersive\s*\{[^}]*\}|body\.office-immersive[^{]*\{[^}]*\}/,
  )
  if (!block) return []
  // 抓 "body.office-immersive" 之后、花括号之前的选择器列表
  const head = block[0].slice(0, block[0].indexOf('{'))
  return head
    .split(',')
    .map((s) => s.trim())
    .filter((s) => s.startsWith('body.office-immersive'))
}

/** 从选择器里取出类名 (不含 body.office-immersive 本身)。 */
function classesOf(selector: string): string[] {
  return (selector.match(/\.[a-zA-Z][\w-]*/g) ?? []).map((c) => c.slice(1))
}

describe('⭐ 沉浸态藏外壳 · 选择器指向真实的类名', () => {
  it('office.css 里确实有 body.office-immersive 规则 (守卫本身别失明)', () => {
    const sels = immersiveSelectors()
    expect(
      sels.length,
      'office.css 里找不到 body.office-immersive 规则 —— 沉浸态不再藏外壳, 或规则被改写了',
    ).toBeGreaterThan(0)
  })

  it('⭐ 沉浸态必须藏**应用左栏**与**全局顶栏**(当前架构的外壳两根栏)', () => {
    const all = immersiveSelectors().flatMap(classesOf)
    // ModuleRail 的 Sider —— 应用左栏 (2026-10-29 起, 工位组并入左栏)
    expect(
      all,
      '沉浸态没藏 .module-rail ⇒ 左栏留在屏幕上, "藏起外壳"没发生',
    ).toContain('module-rail')
    // TopNav 的外层 Header —— 全局顶栏
    expect(
      all,
      '沉浸态没藏 .topnav-shell ⇒ 全局顶栏留在屏幕上, "藏起外壳"没发生',
    ).toContain('topnav-shell')
  })

  it('⭐ 沉浸态不许残留**已删除组件**的类名 (旧 LeftNav / 旧工位栏 / 旧页头)', () => {
    const all = immersiveSelectors().flatMap(classesOf)
    // 这些类的组件都已退场 ⇒ 选择器永远匹配不到 ⇒ 规则等于少写了一半
    const stale = all.filter(
      (c) => c.startsWith('shell-sider') || c === 'station-rail' || c === 'shell-topbar',
    )
    expect(
      stale,
      `沉浸态规则里还有已删除组件的类名 ${stale.join(', ')} —— 它们匹配不到任何元素, 该规则等于少写了一半`,
    ).toEqual([])
  })

  it('⭐ 沉浸态选中的每个类名都真的被组件用上(选择器写对 + 组件真有这个类)', () => {
    const all = immersiveSelectors().flatMap(classesOf)
    for (const c of all) {
      expect(
        classIsUsed(c),
        `沉浸态规则用了类名 .${c}, 但源码里找不到任何组件用它 ⇒ 又是一条静默失效的选择器`,
      ).toBe(true)
    }
  })
})

describe('⭐ 已删除组件的类名不得再被样式层引用', () => {
  /**
   * 旧 LeftNav 已删, 但 shell.css 里还留着它的整套规则
   * (.shell-sider / .shell-brand / .shell-nav-row / .shell-group-*)。
   * 它们不会报错, 只是**永远匹配不到** —— 纯死代码。
   *
   * ⭐ 为什么要在**样式层**查而不是**组件层**查:
   *   组件层查不到(组件早删了), 真正会骗人的地方正是 CSS:
   *   一条指向不存在元素的规则, 读起来却"像"在工作。
   */
  const DEAD_LEFTNAV_CLASSES = [
    'shell-sider',
    'shell-sider-head',
    'shell-sider-body',
    'shell-brand',
    'shell-nav-row',
    'shell-group-title',
    'shell-group-divider',
  ]

  it('shell.css 不含旧 LeftNav 的死规则', () => {
    const shellCss = readFileSync(join(SRC, 'styles', 'shell.css'), 'utf8')
    // ⚠️ 必须先剥掉注释再扫: 注释里**提到**这些类名是合理的
    //   (本仓库的纪律就是"凡是判断写进注释"), 只扫原文会把注释也当成规则 ⇒ 假红。
    const rules = stripCssComments(shellCss)
    const hits = DEAD_LEFTNAV_CLASSES.filter((c) => rules.includes(`.${c}`))
    expect(
      hits,
      `shell.css 里还留着已删除 LeftNav 的死规则: ${hits.join(', ')} —— 它们永远匹配不到元素, 且会误导后来人以为侧栏还在`,
    ).toEqual([])
  })

  /**
   * ⭐ 2026-10-29 双模块 IA 重塑: 又退场了两个组件 ——
   *   · StationRail (工位栏) ⇒ 并入左栏「工位」组
   *   · TopBar (页头标题条) ⇒ 整体撤除
   * 它们在样式层留下的规则同样是**永远匹配不到**的死代码,
   * 而且读起来"像"在工作 —— 所以一并钉住。
   */
  const DEAD_SHELL_CLASSES = [
    'station-rail',
    'station-head',
    'station-body',
    'station-row',
    'station-divider',
    'station-title',
    'shell-topbar',
  ]

  it('shell.css 不含已退场组件 (工位栏 / 页头标题条) 的死规则', () => {
    const shellCss = readFileSync(join(SRC, 'styles', 'shell.css'), 'utf8')
    const rules = stripCssComments(shellCss)
    const hits = DEAD_SHELL_CLASSES.filter((c) => rules.includes(`.${c}`))
    expect(
      hits,
      `shell.css 里还留着已退场组件的死规则: ${hits.join(', ')} —— 它们永远匹配不到元素`,
    ).toEqual([])
  })
})
