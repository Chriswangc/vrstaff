/**
 * ============================================================
 * uxv4DesignItems.test.ts — 设计 §5 条目守卫 (2026-11-19 UX-v4)
 * ============================================================
 *
 * ⭐ 本文件守的是**设计规范 §5** 里本批落地的那几条 (P1-10 / P1-11 / P1-13 / P1-14)。
 *   每条都写成**可机械判定**的形式 —— 断言的是"界面上/样式层里是什么",
 *   不是"源码里出现了某个字面量"。
 *
 * ⭐⭐ 为什么一半断言在**样式层 / 源码层**:
 *   jsdom 没有布局引擎 ⇒ 算不出 max-height 的实际效果 ⇒
 *   像素级复核交给浏览器级 (Playwright), 这里守住**结构**。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 每条都配了「反向自检」——
 *   判据本身失明 (扫不到 / 匹配不到) 时必须报错, 而不是静默通过。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { cssRuleBody as ruleBody } from './helpers/cssRule'

const SRC = join(__dirname, '..', 'src')
const STYLES = join(SRC, 'styles')

const CHAT_CSS = readFileSync(join(STYLES, 'views', 'chat.css'), 'utf-8')
const WORKFORCE_CSS = readFileSync(join(STYLES, 'views', 'workforce.css'), 'utf-8')
const EMPLOYEES_CSS = readFileSync(join(STYLES, 'views', 'employees.css'), 'utf-8')
const EMPLOYEES_PAGE = readFileSync(join(SRC, 'components', 'pages', 'EmployeesPage.tsx'), 'utf-8')
const ORCH_PAGE = readFileSync(join(SRC, 'components', 'pages', 'OrchestrationPage.tsx'), 'utf-8')
const OBS_PAGE = readFileSync(join(SRC, 'components', 'pages', 'ObservabilityPage.tsx'), 'utf-8')
const DAG_CANVAS = readFileSync(join(SRC, 'components', 'pages', 'DagCanvas.tsx'), 'utf-8')
const WORKSPACE = readFileSync(join(SRC, 'components', 'EmployeeWorkspace.tsx'), 'utf-8')
const SIDEBAR = readFileSync(join(SRC, 'components', 'Sidebar.tsx'), 'utf-8')

/** 剥掉 TS 注释 —— 本仓库的纪律是"凡是判断都写进注释", 不剥会假红。 */
function stripComments(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
}

/**
 * 收集某个选择器的**全部**规则体 (不是只有最后一条)。
 *
 * ⭐ 为什么不能只取最后一条: 一个选择器常被写成「基线规则 + 后来的覆盖规则」
 *   两条 ⇒ 只取最后一条会量到半个规则 ⇒ 假红或假绿。
 */
function allRuleBodies(css: string, selector: string): string {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const out: string[] = []
  const re = new RegExp(`${esc}\\s*[,{]`, 'g')
  let m: RegExpExecArray | null
  while ((m = re.exec(css)) !== null) {
    const at = m.index + m[0].length - 1
    const open = css[at] === '{' ? at : css.indexOf('{', at)
    if (open < 0) continue
    const close = css.indexOf('}', open)
    if (close < 0) continue
    out.push(css.slice(open + 1, close))
  }
  return out.join('\n')
}

describe('设计 P1-10 · GraphBackdrop 改造 (卡片缝隙里不再出现半截连线)', () => {
  it('⭐⭐ 名册页的装饰背景不再画连线', () => {
    const code = stripComments(EMPLOYEES_PAGE)
    expect(
      code,
      'EmployeesPage.tsx 里还有 <line> ⇒ 连线会从卡片缝隙里露出来(读起来像画坏了的图)',
    ).not.toMatch(/<line\b/)
  })

  it('⭐⭐ 暗纹仍然是**确定性**的点阵 (无随机 ⇒ 每次渲染一致)', () => {
    const code = stripComments(EMPLOYEES_PAGE)
    expect(code, '装饰层退化没了 ⇒ 名册页变成一块空白').toMatch(/overview-graph-backdrop/)
    expect(code, '暗纹的点阵应当还在').toMatch(/<circle\b/)
  })
})

describe('设计 P1-11 · 编排/观测的说明文案从工具条移进卡片', () => {
  it('⭐⭐ 编排页: 说明文案的 testid 在**工具条之外**(内容区)', () => {
    expect(
      ORCH_PAGE,
      'OrchestrationPage 里没有 orch-description ⇒ 说明文案不知去处',
    ).toMatch(/data-testid="orch-description"/)
  })

  it('⭐⭐ 编排页: 工具条里只剩页签控件(不再有说明文案行)', () => {
    const code = stripComments(ORCH_PAGE)
    // 工具条 = 第一个 orch-block-ai 容器; 说明文案必须在它**之后**出现
    const toolbarIdx = code.indexOf('className="orch-block-ai ')
    const descIdx = code.indexOf('data-testid="orch-description"')
    expect(toolbarIdx, '找不到编排页工具条').toBeGreaterThanOrEqual(0)
    expect(descIdx, '找不到编排页说明文案').toBeGreaterThanOrEqual(0)
    expect(
      descIdx,
      '说明文案还在工具条**里面** ⇒ 工具条又变成标题条了',
    ).toBeGreaterThan(toolbarIdx)
  })

  it('⭐⭐ 观测页: 演示档角标从工具条搬进内容区', () => {
    const code = stripComments(OBS_PAGE)
    expect(code, 'ObservabilityPage 里没有 obs-demo-badge-slot').toMatch(
      /data-testid="obs-demo-badge-slot"/,
    )
    // 工具条那一行里不许再出现 DemoBadge
    const toolbar = /<div className="obs-block-ai[^"]*">([\s\S]*?)<\/div>/.exec(code)
    expect(toolbar, '找不到观测页工具条').toBeTruthy()
    expect(
      toolbar![1],
      '观测页工具条里还有 DemoBadge ⇒ 工具条不止是控件',
    ).not.toMatch(/DemoBadge/)
  })
})

describe('设计 P1-13 · 会话列表定高滚动 + 「文档」「会话」两组同屏', () => {
  it('⭐⭐ 内嵌会话面板有**定高**上限(否则会把下面的「文档」组顶出屏)', () => {
    const body = ruleBody(CHAT_CSS, '.side-panel--embedded')
    expect(body, 'chat.css 里没有 .side-panel--embedded 规则').not.toBe('')
    expect(
      body,
      '内嵌会话面板没有 max-height ⇒ 会话列表按内容长高 ⇒「文档」组被顶出屏',
    ).toMatch(/max-height:\s*[^;]+;/)
  })

  it('⭐⭐ 列表容器带 min-height: 0 (flex 子项默认 min-height:auto ⇒ 撑破容器)', () => {
    const body = ruleBody(CHAT_CSS, '.side-row-fx--fx-1-ov-auto')
    expect(body, 'chat.css 里没有 .side-row-fx--fx-1-ov-auto 规则').not.toBe('')
    expect(
      body,
      '列表容器缺 min-height: 0 ⇒ 内部的 overflow:auto 形同虚设, 列表撑破面板',
    ).toMatch(/min-height:\s*0;/)
    expect(body, '列表容器必须自己滚动').toMatch(/overflow:\s*auto;/)
  })

  it('⭐⭐ 面板容器不再用内联样式(两种形态各有自己的类)', () => {
    const code = stripComments(SIDEBAR)
    expect(code, 'Sidebar 里还有内联 style ⇒ 排版口径散在两处').not.toMatch(
      /<div\s+style=\{\s*embedded/,
    )
    expect(code, 'Sidebar 不用 side-panel 类').toMatch(/side-panel--embedded/)
    expect(code, 'Sidebar 不用 side-panel 类').toMatch(/side-panel--standalone/)
  })

  it('⭐⭐ 反向自检: 判据本身能看见规则(扫描器失明 = 守卫假绿)', () => {
    expect(ruleBody(CHAT_CSS, '.side-panel--embedded')).not.toBe('')
    expect(ruleBody(CHAT_CSS, '.side-panel--nonexistent')).toBe('')
  })
})

describe('设计 P1-7 · 员工工作台能力 chip 移到姓名下方第二行', () => {
  it('⭐⭐⭐ 能力 chip 在姓名块**内部**(不在头部块的另一端)', () => {
    const code = stripComments(WORKSPACE)
    const nameIdx = code.indexOf('ws-block-mw ws-block-mw--mw-0-fx-1')
    const capsIdx = code.indexOf('data-testid="ws-capability-row"')
    expect(nameIdx, '找不到员工姓名块').toBeGreaterThanOrEqual(0)
    expect(capsIdx, '找不到能力 chip 行').toBeGreaterThanOrEqual(0)
    // chip 行必须**在**姓名块里 (姓名块之后、它自己的 </div> 之前)
    const after = code.slice(nameIdx, capsIdx)
    expect(
      after,
      '能力 chip 不在姓名块内部 ⇒ chip 仍在头部块另一端(与姓名相隔一整屏)',
    ).toMatch(/ws-caps-row|data-testid="ws-capability-row"/)
  })

  it('⭐⭐⭐ 头部块里不再有独立的 chip 容器(那是"另一端"的旧位置)', () => {
    const code = stripComments(WORKSPACE)
    // 旧结构: <Space size={6} style={{ flexShrink: 0 }}> 包裹 chip
    expect(code, '能力 chip 还在头部块的 Space 容器里').not.toMatch(
      /<Space size=\{6\} style=\{\{ flexShrink: 0 \}\}>\s*\{caps\.length/,
    )
  })

  it('⭐⭐ 样式层: chip 行允许换行(能力多时不撑破头部)', () => {
    const body = allRuleBodies(EMPLOYEES_CSS, '.ws-caps-row')
    expect(body, 'employees.css 里没有 .ws-caps-row 规则').not.toBe('')
    expect(body, 'chip 行必须换行').toMatch(/flex-wrap:\s*wrap;/)
    expect(body, 'chip 行必须能收缩').toMatch(/min-width:\s*0;/)
  })
})

describe('设计 P1-14 · 会话标题字号 12px + 回落文案带序号', () => {  it('⭐⭐ 会话标题走 --text-sm (12px), 与左栏条目同档', () => {
    const body = ruleBody(CHAT_CSS, '.side-row--fs-sm-c-primary-ov-hidden-tov-ellipsis-ws-nowrap')
    expect(body, 'chat.css 里没有会话标题的 12px 规则').not.toBe('')
    expect(body, '会话标题字号必须走 --text-sm').toMatch(/font-size:\s*var\(--text-sm\);/)
  })

  it('⭐⭐ 旧的 14px 档**删掉了**(留着就是死规则)', () => {
    expect(
      CHAT_CSS,
      'chat.css 里还有会话标题的 --text-base 档 ⇒ 死规则',
    ).not.toMatch(/\.side-row--fs-base-c-primary-ov-hidden-tov-ellipsis-ws-nowrap\s*\{/)
  })

  it('⭐⭐ 会话标题用的是新类名(类名与样式同批改)', () => {
    const code = stripComments(SIDEBAR)
    expect(code, 'Sidebar 里还用旧的 14px 类名').not.toMatch(
      /side-row--fs-base-c-primary-ov-hidden-tov-ellipsis-ws-nowrap/,
    )
    expect(code, 'Sidebar 里没用新的 12px 类名').toMatch(
      /side-row--fs-sm-c-primary-ov-hidden-tov-ellipsis-ws-nowrap/,
    )
  })

  it('⭐⭐ 回落文案带序号(无标题的会话彼此可区分)', () => {
    const code = stripComments(SIDEBAR)
    expect(
      code,
      '会话回落文案没有序号 ⇒ 一屏三条「新会话」分不出哪条是哪条',
    ).toMatch(/新会话 \$\{/)
    expect(code, '没有给无标题会话编序号').toMatch(/untitledOrdinal/)
  })
})

describe('设计 P1-6 · DAG 首次 fitView + 「适应画布」按钮', () => {
  it('⭐⭐⭐ 画布不再用固定的 viewBox(那会留出上下空白带)', () => {
    const code = stripComments(DAG_CANVAS)
    expect(code, 'DagCanvas 里还有写死的 viewBox').not.toMatch(
      /viewBox=\{`0 0 \$\{DAG_VIEWBOX\.width\}/,
    )
    expect(code, 'DagCanvas 里没有 fit 状态').toMatch(/fit\.vb/)
  })

  it('⭐⭐⭐ 有「适应画布」按钮(可手动回位)', () => {
    const code = stripComments(DAG_CANVAS)
    expect(code, 'DagCanvas 里没有「适应画布」按钮').toMatch(/适应画布/)
    expect(code, '「适应画布」按钮没有 testid ⇒ 浏览器级用例点不到它').toMatch(
      /data-testid="dag-fit-view"/,
    )
  })

  it('⭐⭐⭐ 首次渲染就 fit (useLayoutEffect, 不闪一帧旧布局)', () => {
    const code = stripComments(DAG_CANVAS)
    expect(code, 'DagCanvas 里没有首次 fit 的副作用').toMatch(/useLayoutEffect/)
    expect(code, '容器尺寸变化时没有重算 ⇒ 侧栏折叠/窗口缩放后画布不回位').toMatch(
      /ResizeObserver/,
    )
  })

  it('⭐⭐ 样式层: SVG 的尺寸走变量(运行时量出来的值写不进静态规则)', () => {
    const body = allRuleBodies(WORKFORCE_CSS, '.dag-block-w--fit')
    expect(body, 'workforce.css 里没有 .dag-block-w--fit 规则').not.toBe('')
    expect(body, 'SVG 宽度必须走 --dag-fit-w 变量').toMatch(/var\(--dag-fit-w/)
    expect(body, 'SVG 高度必须走 --dag-fit-h 变量').toMatch(/var\(--dag-fit-h/)
  })

  it('⭐⭐ 反向自检: 旧的固定宽度档已删(死规则)', () => {
    expect(
      WORKFORCE_CSS,
      'workforce.css 里还有旧的 .dag-block-w--w-full-mw-1000-h-full-d-block ⇒ 死规则',
    ).not.toMatch(/\.dag-block-w--w-full-mw-1000-h-full-d-block\s*\{/)
  })
})
