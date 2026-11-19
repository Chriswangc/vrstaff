/**
 * ============================================================
 * cardColumns.test.ts — 卡片网格的列数纪律 (2026-11-19 批次 UX-v3)
 *   设计 P0-9 (定死列数) / P1-5 (指标卡 2 组 × 4 张) / P1-8 (容器自适应)
 * ============================================================
 *
 * ⭐⭐ 守的是**列数口径只有一处**:
 *   主管页四个区块(能力条 / 常见问题 / 团队 / 快捷入口)此前各写各的
 *   (auto-fit 240px / auto-fill 240px / …) ⇒ 同一屏里**列数不一样、
 *   卡宽不一样** ⇒ 「常见问题」行右缘与「团队」行右缘错开 (设计实测)。
 *   ⇒ 收敛成**一个** token: `--card-cols`, 消费点一律写
 *     `repeat(var(--card-cols), minmax(0, 1fr))`。
 *
 * ⭐⭐ 为什么一半断言在**源码层**:
 *   jsdom 没有布局引擎 ⇒ 算不出 grid-template-columns ⇒
 *   DOM 层的"列数一致"断言在单测里恒绿 (判据失明)。
 *   ⇒ 列数口径在**样式层**断言 (机械、可读), 条目**数量**在 DOM 层断言,
 *     像素级复核交给浏览器级 (Playwright 实测见交付报告)。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 它断言的是"这些网格都走同一个 token"。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen } from '@testing-library/react'
import { cssRuleBody as ruleBody } from './helpers/cssRule'
import ChiefHome from '../src/components/ChiefHome'
import { useProfileStore } from '../src/stores/profile'
import { useWorkforceStore } from '../src/stores/workforce'

const STYLES = join(__dirname, '..', 'src', 'styles')
const TOKENS_CSS = readFileSync(join(STYLES, 'tokens.css'), 'utf-8')
const EMPLOYEES_CSS = readFileSync(join(STYLES, 'views', 'employees.css'), 'utf-8')
const WORKFORCE_CSS = readFileSync(join(STYLES, 'views', 'workforce.css'), 'utf-8')
const CHIEF_HOME = readFileSync(join(__dirname, '..', 'src', 'components', 'ChiefHome.tsx'), 'utf-8')

/**
 * 主管页四个区块的网格类名 (设计 P0-9: 四块同列数 ⇒ 右缘对齐)。
 *
 * ⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-10-a) 之后分两类:
 *   · **条目数固定为 4** 的两块 (能力条 / 快捷入口) ⇒ 继续走「定死 --card-cols 列」
 *     的网格 (4 张时末行必然满宽, 不存在半行空缺);
 *   · **条目数由数据决定** 的两块 (常见问题 / 团队) ⇒ 改成 flex 换行 + 每张卡
 *     按 --card-cols 算基准宽 ⇒ 3/5/7 张时**末行自动撑满**
 *     (定死列数时末行只占 k 格 ⇒ 半行空缺 ⇒ 末行右缘离容器右缘差一大截)。
 * ⇒ 两类的**列数口径都还是 --card-cols 一处**, 只是落点不同。
 */
const CHIEF_FIXED_GRID_CLASSES = [
  '.chief-block-d-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-sp-8siquq',
  '.chief-row-gtc-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-space-3',
]

const CHIEF_WRAP_GRID_CLASSES = [
  '.chief-row--d-flex-fw-wrap-g-space-3',
  '.chief-row-gtc--d-flex-fw-wrap-g-space-3',
]

/** 两块换行网格的**每张卡**的基准宽规则 (列数口径的落点) */
const CHIEF_WRAP_ITEM_CLASS = '.chief-row-item--fb-1-1-card-cols'

/**
 * 取一条规则体 —— 复用 tests/helpers/cssRule.ts (注释命中 / 覆盖规则 /
 * 选择器列表 三种"判据失明"都在那里处理掉了)。
 */

beforeEach(() => {
  useProfileStore.setState({
    welcome: { title: '主管', description: '团队的主管' },
    suggestions: [
      { key: 'q1', label: '问题一', intent: 'knowledge' },
      { key: 'q2', label: '问题二', intent: 'knowledge' },
    ],
    loaded: true,
  })
  useWorkforceStore.setState({
    employees: [
      {
        employee_id: 'finance',
        display_name: '财务专员',
        title: '结算',
        node: 'n',
        handoff_targets: [],
        description: '报销',
        avatar: 'finance',
        status: 'idle',
        capabilities: [],
        duties: [],
      },
    ] as any,
    loadingRoster: false,
    rosterError: null,
  })
})

describe('卡片列数口径 (设计 P0-9)', () => {
  it('⭐⭐⭐ tokens.css 里有唯一的列数 token (--card-cols: 4)', () => {
    expect(
      TOKENS_CSS,
      'tokens.css 里没有 --card-cols ⇒ 列数又散回各处了',
    ).toMatch(/--card-cols:\s*4;/)
  })

  it('⭐⭐⭐ 主管页四个网格的**列数口径全部**走 --card-cols', () => {
    // ① 条目数固定的两块: 定死列数
    for (const cls of CHIEF_FIXED_GRID_CLASSES) {
      const body = ruleBody(EMPLOYEES_CSS, cls)
      expect(body, `employees.css 里没有规则 ${cls}`).not.toBe('')
      expect(
        body,
        `${cls} 的列数没走 --card-cols ⇒ 四块列数会不一样(右缘对不齐)`,
      ).toMatch(/grid-template-columns:\s*repeat\(var\(--card-cols\),\s*minmax\(0,\s*1fr\)\)/)
    }
    // ② 条目数由数据决定的两块: flex 换行 + 基准宽按 --card-cols 算
    for (const cls of CHIEF_WRAP_GRID_CLASSES) {
      const body = ruleBody(EMPLOYEES_CSS, cls)
      expect(body, `employees.css 里没有规则 ${cls}`).not.toBe('')
      expect(body, `${cls} 必须换行(末行才能撑满)`).toMatch(/flex-wrap:\s*wrap;/)
    }
    const itemBody = ruleBody(EMPLOYEES_CSS, CHIEF_WRAP_ITEM_CLASS)
    expect(itemBody, `employees.css 里没有规则 ${CHIEF_WRAP_ITEM_CLASS}`).not.toBe('')
    expect(
      itemBody,
      '每张卡的基准宽没走 --card-cols ⇒ 列数口径散成两处',
    ).toMatch(/flex:\s*1 1 calc\(\(100% - \(var\(--card-cols\) - 1\)/)
  })

  it('⭐⭐⭐ 主管页四个网格的类名与样式层**逐字一致** (类名与组件同批改)', () => {
    for (const cls of [...CHIEF_FIXED_GRID_CLASSES, ...CHIEF_WRAP_GRID_CLASSES]) {
      expect(
        CHIEF_HOME,
        `ChiefHome.tsx 里没用 ${cls} ⇒ 样式层那条规则是死的`,
      ).toContain(cls.replace(/^\./, ''))
    }
    expect(
      CHIEF_HOME,
      'ChiefHome.tsx 里没用每张卡的基准宽类 ⇒ 末行不会撑满',
    ).toContain(CHIEF_WRAP_ITEM_CLASS.replace(/^\./, ''))
  })

  it('⭐⭐ 主管页的旧列数写法 (auto-fit/auto-fill + minmax(240px…)) 已经消失', () => {
    const old = EMPLOYEES_CSS.match(
      /grid-template-columns:\s*repeat\(auto-(fit|fill),\s*minmax\(240px/g,
    )
    expect(
      old,
      `employees.css 里还有 ${old?.length ?? 0} 处 240px 的 auto-fit/auto-fill 列数 ⇒ 主管页的列数口径仍分叉`,
    ).toBeNull()
  })
})

describe('主管页四个区块的条目数 (设计 P0-9)', () => {
  it('⭐⭐⭐ 能力条**四条** (三条时第四格空着 ⇒ 这一行比别行短一截)', () => {
    render(<ChiefHome />)
    const abilities = screen.getByTestId('chief-abilities')
    expect(abilities.children.length).toBe(4)
  })

  it('⭐⭐⭐ 快捷入口**四条** (补「观测面板」—— 既有视图, 不新增 view id)', () => {
    render(<ChiefHome />)
    expect(screen.getByTestId('chief-quicklink-observability')).toBeTruthy()
    expect(
      document.querySelectorAll('[data-testid^="chief-quicklink-"]').length,
    ).toBe(4)
  })
})

describe('观测指标卡按语义分 2 组 × 4 张 (设计 P1-5)', () => {
  it('⭐⭐⭐ 指标卡网格走 --card-cols (与主管页同口径)', () => {
    const body = ruleBody(WORKFORCE_CSS, '.obs-metric-grid')
    expect(body, 'workforce.css 里没有 .obs-metric-grid 规则').not.toBe('')
    expect(body).toMatch(
      /grid-template-columns:\s*repeat\(var\(--card-cols\),\s*minmax\(0,\s*1fr\)\)/,
    )
  })
})

describe('任务页签双列改容器自适应 (设计 P1-8)', () => {
  it('⭐⭐⭐ 双列网格改 auto-fit (容器不够宽时折成单列, 不压扁右列)', () => {
    const body = ruleBody(
      EMPLOYEES_CSS,
      '.ws-row-d--d-grid-gtc-repeat-auto-fit-minmax-360px-1fr-g-16',
    )
    expect(body, 'employees.css 里没有 auto-fit 版的任务网格规则').not.toBe('')
    expect(body).toMatch(
      /grid-template-columns:\s*repeat\(auto-fit,\s*minmax\(360px,\s*1fr\)\)/,
    )
  })

  it('⭐⭐ 视口媒体查询那条退化规则**删掉了** (容器自适应不需要视口断点)', () => {
    expect(
      EMPLOYEES_CSS,
      'employees.css 里还有 @media (max-width: 720px) ⇒ 旧的双列退化规则没删干净',
    ).not.toMatch(/@media\s*\(max-width:\s*720px\)/)
  })
})
