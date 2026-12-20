/**
 * ============================================================
 * drawerFamily.test.tsx — 抽屉家族的**统一契约** (2026-10-31 批次 8-W)
 * ============================================================
 *
 * ⭐⭐ 为什么要有这份守卫:
 *   8-W 把"抽屉一律非模态"这条规则**从注释搬进代码** ——
 *   而搬进代码的同一刻, 它就有了**唯一的真相源**: 全仓每一个 <Drawer> 外壳。
 *   此前这条规则只活在 AppDrawer.tsx 的注释里, 于是:
 *     · TraceRunDrawer / ExtensionManager / GraphView 三个外壳**都带全屏遮罩**
 *       ⇒ 开着抽屉, 左栏点不动 ⇒ "切模块变便宜"这条路被遮罩堵死
 *     · 三个外壳的宽度写死 px (720 / 560 / 400) ⇒ 窄屏上整个抽屉被推出视口
 *     · rc-drawer 默认 autoFocus=true ⇒ 抽屉一打开就把用户的位置拽走
 *   ⇒ 本守卫让"规则只写一处"这件事**真的**只写在一处。
 *
 * ⭐⭐⭐ 三条判据纪律(本文件自己就是范例):
 *   1. **扫描要剥注释** —— 仓库纪律是"凡是判断都写进注释",
 *      而注释里**提到** <Drawer> 是正常写法 ⇒ 不剥就假红。
 *   2. **必须同时守肯定式** —— 只断言"每个外壳都有 mask={false}"的话,
 *      把**整段外壳删掉**也能全绿 ⇒ 另加一条数量闸门(≥ N 个外壳)。
 *   3. **扫描器自己也要被验** —— 提取器失明 = 判据失明
 *      ⇒ 另有一条"扫描器能看见已知外壳"的自检。
 *
 * ⭐ 宽度那条为什么不能一眼扫出来:
 *   AppDrawer 的 width 是 `width={width}` (来自 stores/drawer.ts 的 DRAWER_WIDTHS),
 *   其余三个是字面量 ⇒ 所以判据分两层:
 *   ① 每个外壳都必须有 width;
 *   ② 字面量必须写成 min(x, 100vw); 标识符必须**指向 DRAWER_WIDTHS**,
 *      而 DRAWER_WIDTHS 的每个值都必须写成 min(x, 100vw)。
 *   ⇒ 这样"固定 px"无论藏在哪一层都露馅。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, waitFor } from '@testing-library/react'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = join(__dirname, '..', 'src')

// ============================================================
// 扫描器
// ============================================================

function allFiles(dir: string, exts: string[]): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      out.push(...allFiles(full, exts))
    } else if (exts.some((e) => entry.endsWith(e))) {
      out.push(full)
    }
  }
  return out
}

/**
 * 剥注释。
 *
 * ⚠️ 行注释只剥**整行**的 (行首是两条斜杠的那种) —— 若是把行内那两条斜杠也剥掉,
 *   字符串里的 'https://…' 会被当成行注释起点, 把后面整行吃掉
 *   ⇒ 扫描结果会**少**东西, 而"少"是静默的。
 */
function stripComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')
}

/**
 * 取出一个 JSX 开标签的**属性文本**。
 *
 * ⭐⭐ 为什么不能用 `<Drawer[^>]*>`:
 *   属性里常有 `onClose={() => close()}` —— 那个 `=>` 里的 `>` 会把
 *   正则截断, 于是**恰好带回调的那个外壳**被漏掉。
 *   ⇒ 必须**括号配平**地扫。
 */
function openTagAttrs(src: string, tagName: string): string[] {
  const out: string[] = []
  const needle = `<${tagName}`
  let idx = 0
  for (;;) {
    const at = src.indexOf(needle, idx)
    if (at < 0) break
    idx = at + needle.length
    // 排除 <DrawerFoo 这种更长标识符
    const nextCh = src[idx]
    if (nextCh && /[A-Za-z0-9_]/.test(nextCh)) continue

    let i = idx
    let depth = 0
    let quote: string | null = null
    for (; i < src.length; i++) {
      const ch = src[i]
      if (quote) {
        if (ch === '\\') {
          i++
          continue
        }
        if (ch === quote) quote = null
        continue
      }
      if (ch === '"' || ch === "'" || ch === '`') {
        quote = ch
        continue
      }
      if (ch === '{') {
        depth++
        continue
      }
      if (ch === '}') {
        depth--
        continue
      }
      if (ch === '>' && depth === 0) break
    }
    if (i < src.length) out.push(src.slice(idx, i))
  }
  return out
}

interface Shell {
  file: string
  attrs: string
  src: string
}

function scanDrawerShells(): Shell[] {
  const out: Shell[] = []
  for (const file of allFiles(SRC, ['.tsx'])) {
    const raw = readFileSync(file, 'utf-8')
    const src = stripComments(raw)
    for (const attrs of openTagAttrs(src, 'Drawer')) {
      out.push({ file: relative(SRC, file).replace(/\\/g, '/'), attrs, src })
    }
  }
  return out
}

const SHELLS = scanDrawerShells()

/**
 * 窄屏主导航也是 Drawer，但它是模态导航面板：遮罩可点关闭、选页自动收起。
 * 内容详情抽屉的非模态契约仍逐一检查其余外壳；导航 Drawer 的行为由 appShell.test 守护。
 */
const NAVIGATION_SHELL = 'components/layout/AppSidebar.tsx'
const DETAIL_SHELLS = SHELLS.filter((shell) => shell.file !== NAVIGATION_SHELL)

/** 响应式宽度: min(x, 100vw)。 */
const RESPONSIVE_WIDTH = /min\(\s*\d+(?:px|vw|%)\s*,\s*100vw\s*\)/

/** DRAWER_WIDTHS (stores/drawer.ts) —— 全局抽屉宽度的唯一真相源。 */
function drawerWidths(): Record<string, string> {
  const src = stripComments(readFileSync(join(SRC, 'stores', 'drawer.ts'), 'utf-8'))
  const start = src.indexOf('export const DRAWER_WIDTHS')
  expect(start, 'stores/drawer.ts 里找不到 DRAWER_WIDTHS —— 判据失效了(守卫会假绿)').toBeGreaterThan(-1)
  // ⭐ 只取 DRAWER_WIDTHS 那个对象体（到它的收尾大括号为止）
  //   ⇒ 否则后面的别的对象也会被扫进来。
  const end = src.indexOf('}', start)
  const body = src.slice(start, end)
  const entries: Record<string, string> = {}
  // ⭐⭐⭐ 8-X 实测修掉的**判据失明**: 键**可能带引号也可能不带**
  //   (`graph:` vs `'retrieval-config':`) ⇒ 旧正则只认带引号的键
  //   ⇒ 5 个键里实际只检查了 1 个 ⇒ 「每个值都是 min(x, 100vw)」是句空话。
  const re = /(['"]?)([A-Za-z_$][\w$-]*)\1\s*:\s*'([^']*)'/g
  let m: RegExpExecArray | null
  while ((m = re.exec(body)) !== null) entries[m[2]] = m[3]
  return entries
}

// ============================================================
// 判据
// ============================================================

describe('抽屉家族 · 统一契约 (8-W)', () => {
  it('⭐⭐ 扫描器本身有效: 它**看得见**已知的每一个抽屉外壳 (自证)', () => {
    const files = SHELLS.map((s) => s.file)
    const known = [
      'components/AppDrawer.tsx',
      'components/TraceRunDrawer.tsx',
      'components/ExtensionManager.tsx',
      'components/GraphView.tsx',
      // 2026-12-21 页面模板的详情抽屉 (与 URL ?detail=<id> 同步)
      'components/ui/DetailDrawer.tsx',
    ]
    for (const k of known) {
      expect(files, `扫描器没看见 ${k} ⇒ 提取器失明 = 判据失明`).toContain(k)
    }
  })

  it('⭐⭐⭐ 外壳数量不得少于 4 (防"整段删掉"骗过扫描)', () => {
    // ⭐ 只守否定式("每个外壳都有 mask={false}")的话, 把抽屉全删了也能全绿。
    expect(
      DETAIL_SHELLS.length,
      `只扫到 ${DETAIL_SHELLS.length} 个详情抽屉外壳 (${DETAIL_SHELLS.map((s) => s.file).join(', ')}) `
        + `⇒ 要么是有人删了外壳, 要么是扫描器失明了。`,
    ).toBeGreaterThanOrEqual(4)
  })

  it('⭐⭐⭐ 每一个抽屉外壳都**非模态** (mask={false})', () => {
    const bad = DETAIL_SHELLS.filter((s) => !/mask\s*=\s*\{\s*false\s*\}/.test(s.attrs)).map((s) => s.file)
    expect(
      bad,
      `这些抽屉外壳带着全屏遮罩 ⇒ 开着抽屉左栏点不动, "切模块变便宜"被堵死:\n  ${bad.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐ 每一个抽屉外壳都**不抢焦点** (autoFocus={false})', () => {
    const bad = DETAIL_SHELLS.filter((s) => !/autoFocus\s*=\s*\{\s*false\s*\}/.test(s.attrs)).map((s) => s.file)
    expect(
      bad,
      `这些抽屉外壳开着就把焦点拽走 ⇒ 用户的位置被偷走(Tab 还会在抽屉里打转):\n  ${bad.join('\n  ')}`,
    ).toEqual([])
  })

  it('⭐⭐ 每一个抽屉外壳的宽度都不出屏 (min(x, 100vw) 或指向 DRAWER_WIDTHS)', () => {
    const problems: string[] = []
    for (const shell of DETAIL_SHELLS) {
      const literal = shell.attrs.match(/width\s*=\s*"([^"]*)"/)
      const ident = shell.attrs.match(/width\s*=\s*\{\s*([A-Za-z_$][\w$]*)\s*\}/)
      if (literal) {
        if (!RESPONSIVE_WIDTH.test(literal[1])) {
          problems.push(`${shell.file}: width="${literal[1]}" 写死了像素, 窄屏上整个抽屉会被推出视口`)
        }
        continue
      }
      if (ident) {
        const w = ident[1]
        const pointsAtSource = shell.src
          .split('\n')
          .some((line) => line.includes('DRAWER_WIDTHS') && new RegExp(`\\b${w}\\b`).test(line))
        if (!pointsAtSource) {
          problems.push(
            `${shell.file}: width={${w}} 既不是 min(x, 100vw), 也没指向 DRAWER_WIDTHS ⇒ 宽度来源不明`,
          )
        }
        continue
      }
      problems.push(`${shell.file}: 没有 width 属性 ⇒ 抽屉宽度不受控`)
    }
    expect(problems, problems.join('\n')).toEqual([])
  })

  it('⭐⭐ DRAWER_WIDTHS 的每一个值都是 min(x, 100vw)', () => {
    const entries = drawerWidths()
    expect(Object.keys(entries).length, 'DRAWER_WIDTHS 是空的 —— 判据失效了').toBeGreaterThan(0)
    const bad = Object.entries(entries)
      .filter(([, v]) => !RESPONSIVE_WIDTH.test(v))
      .map(([k, v]) => `${k}: "${v}"`)
    expect(bad, `DRAWER_WIDTHS 里写死了像素:\n  ${bad.join('\n  ')}`).toEqual([])
  })

  it('⭐⭐⭐ 宽度提取器看得见 DRAWER_WIDTHS 的每一个键(判据失明 = 守卫假绿)', () => {
    // ⭐⭐⭐ 8-X 实测: 旧提取正则只认**带引号**的键(`'retrieval-config':`)
    //   而 `document:` / `graph:` / `notification:` / `employee:` 都没被看见
    //   ⇒ 「每个值都是 min(x, 100vw)」这条判据实际只检查了 5 个键里的 1 个
    //   ⇒ 别的键写死像素也会全绿 ⇒ **判据失明**。
    //   ⇒ 这条自证把「提取器看得见几个键」钉死(提取器失明 = 判据失明)。
    // ⭐⭐ 2026-12-16 S5: 虚拟办公室 employee 与旧 AO ontology-detail 退役,
    //   新增设备详情 device。
    const entries = drawerWidths()
    expect(
      Object.keys(entries).sort(),
      '宽度提取器漏了键 ⇒ 宽度判据只看了一部分(判据失明 ⇒ 守卫假绿)',
    ).toEqual(['device', 'document', 'graph', 'notification', 'retrieval-config'])
  })

  it('⭐⭐⭐ 每一个抽屉外壳都接了 **ESC 兜底** (useDrawerEscape)', () => {
    // ⭐⭐⭐ 8-W 实测踩到的回归: 我们给所有外壳加了 `autoFocus={false}`
    //   (非模态面板不该抢用户的位置), 而 rc-drawer 的 ESC 处理挂在**面板**的
    //   onKeyDown 上 ⇒ 焦点不在面板里就收不到 ESC ⇒ **ESC 关不掉抽屉**。
    //   ⇒ 修法 = 焦点在抽屉外时由 `useDrawerEscape` 在 document 上兜。
    //   ⇒ 这条判据让"新加的外壳也必须接兜底" —— 否则又是一个只活在注释里的规则。
    const bad = DETAIL_SHELLS.filter((s) => !/useDrawerEscape\s*\(/.test(s.src)).map((s) => s.file)
    expect(
      bad,
      `这些抽屉外壳没接 useDrawerEscape ⇒ 因为它们 autoFocus={false}, `
        + `焦点不在面板里 ⇒ rc-drawer 收不到 ESC ⇒ ESC 关不掉抽屉:\n  ${bad.join('\n  ')}`,
    ).toEqual([])
  })
})

// ============================================================
// 渲染级 (效果, 不是机制)
// ============================================================

vi.mock('../src/api/traces', () => ({
  getTraceRun: vi.fn().mockResolvedValue({ spans: [] }),
}))

// ⭐⭐⭐ 8-W 收尾实测: 这个 import 必须放在**文件顶层**, 不能放在**用例体内**。
//   实测(探针): `await import('../src/components/TraceRunDrawer')` 要 **4272ms**
//   (antd 那一整张模块图), 而 render 只要 134ms。
//   ⇒ 放在用例体内 ⇒ 这 4.3 秒记在**用例**的 20s testTimeout 里
//     ⇒ 全量并行(本机空闲内存长期 < 1.1GB)下它就是**最先超时的那一条**
//     ⇒ 症状: "Test timed out in 20000ms"(红因是 timeout, 不是断言不成立)。
//   ⇒ 放到顶层 ⇒ 成本记在 **collect** 阶段(预算大得多)
//     ⇒ 与本仓既有写法一致(traceDegradation / fetchStateConsumers 等都是顶层 await import)。
//   ⇒ ⚠️ vi.mock 会被 vitest **提升**到所有 import 之上 ⇒ 顶层 import 拿到的仍是 mock。
const TraceRunDrawer = (await import('../src/components/TraceRunDrawer')).default

describe('抽屉家族 · 渲染级 (8-W)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })
  afterEach(() => {
    vi.clearAllMocks()
  })

  it('⭐⭐⭐ 抽屉开着时页面上**没有**全屏遮罩 (静态扫描之外的第二个来源)', async () => {
    render(<TraceRunDrawer runId="run_1" open onClose={() => undefined} />)

    await waitFor(() => {
      expect(document.querySelectorAll('.ant-drawer').length, '抽屉根本没渲染出来').toBeGreaterThan(0)
    })

    // ⚠️ 判的是**效果**: 页面上真的没有那层遮罩, 而不是"props 写了 mask={false}"。
    expect(
      document.querySelectorAll('.ant-drawer-mask').length,
      '抽屉还在渲染全屏遮罩 ⇒ 左栏被挡住, 切模块的路被堵死',
    ).toBe(0)
  })

  it('⭐⭐⭐ 焦点**不在抽屉里**时按 ESC ⇒ 抽屉真的关掉了 (8-W 回归的守门)', async () => {
    const onClose = vi.fn()
    render(<TraceRunDrawer runId="run_1" open onClose={onClose} />)

    await waitFor(() => {
      expect(document.querySelectorAll('.ant-drawer').length, '抽屉根本没渲染出来').toBeGreaterThan(0)
    })

    // ⭐⭐⭐ 关键: **不点抽屉里的任何东西** —— 焦点留在 body 上,
    //   这正是 `autoFocus={false}` 之后的常态。
    //   ⇒ rc-drawer 自己的 ESC 处理器收不到按键 ⇒ 必须靠 useDrawerEscape 兜。
    expect(
      document.activeElement,
      '焦点居然已经在抽屉里了 ⇒ 这条用例测不到「焦点在抽屉外」那条路径',
    ).not.toBe(document.querySelector('.ant-drawer-content'))

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await waitFor(() => {
      expect(onClose, '按 ESC 之后抽屉没有关 ⇒ ESC 关不掉抽屉 (autoFocus 回归)').toHaveBeenCalled()
    })
  })
})
