/**
 * ============================================================
 * brandLanding.test.tsx — 品牌位落点只有一个出处 (PRD F-04-c)
 * ============================================================
 *
 * ⭐ 守的是什么:
 *   2026-11-19 批次 UX-v2 之前的 TopNav 里, 品牌位**硬编码** `jumpToView('employees')`
 *   ⇒ 而 `views.ts::MODULES` 里「虚拟员工模块的默认画布」是**办公室场景**
 *   ⇒ 同一件事有两套口径: 左栏模块切换器落办公室, 品牌位落全部员工。
 *   ⇒ 用户点品牌位得到的结果与"模块默认画布"对不上, 文档与实现也对不上。
 *
 * ⭐ 判据是「**同一个函数**算出来的结果」, 不是"某个字面量":
 *   断言 `pendingView === MODULES.find(m => m.id === 'workforce').defaultView`
 *   ⇒ 谁改了 views.ts 的 defaultView, 这里跟着变 (那是**应该**变的);
 *   谁在 TopNav 里另写一份落点, 这里立刻红。
 *
 * ⭐⭐ 为什么要配一条**源码层**断言:
 *   只守"点了落到哪"不够 —— 有人可以把 TopNav 改回硬编码, 而恰好
 *   'employees' 与 defaultView 相同 ⇒ 效果层分不出来。
 *   ⇒ 源码层再钉一次: TopNav 里不许出现 `jumpToView('employees')` 这类字面量。
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import TopNav from '../src/components/TopNav'
import { MODULES } from '../src/views'
import { useNavigationStore } from '../src/stores/navigation'

const SRC = join(__dirname, '..', 'src')

/** 品牌位的默认落点 —— 取自注册表, 不是测试里另写一份。 */
const WORKFORCE_DEFAULT = MODULES.find((m) => m.id === 'workforce')?.defaultView

describe('TopNav 品牌位落点 (PRD F-04-c)', () => {
  beforeEach(() => {
    useNavigationStore.setState({ pendingView: null })
  })

  afterEach(() => {
    cleanup()
  })

  it('注册表里必须有 workforce 模块的默认画布 (前置条件)', () => {
    expect(WORKFORCE_DEFAULT, 'views.ts 里没有 workforce 模块 ⇒ 判据无法成立').toBeTruthy()
  })

  it('⭐⭐ 点击品牌位 ⇒ 落到 MODULES 的 workforce 默认画布', () => {
    const { container } = render(<TopNav />)
    const brand = container.querySelector('.topnav-brand')
    expect(brand, '顶栏没有品牌位 ⇒ 判据无法成立').toBeTruthy()

    fireEvent.click(brand as HTMLElement)

    expect(useNavigationStore.getState().pendingView).toBe(WORKFORCE_DEFAULT)
  })

  it('⭐⭐ 品牌位是原生按钮，键盘激活落到**同一个**落点', () => {
    const { container } = render(<TopNav />)
    const brand = container.querySelector('.topnav-brand')
    expect(brand).toBeTruthy()
    expect(brand?.tagName, '品牌位退回不可键盘激活的 div').toBe('BUTTON')

    ;(brand as HTMLButtonElement).focus()
    expect(document.activeElement, '品牌位不能获得键盘焦点').toBe(brand)
    fireEvent.click(brand as HTMLElement)

    expect(useNavigationStore.getState().pendingView).toBe(WORKFORCE_DEFAULT)
  })

  it('⭐⭐⭐ 源码层: TopNav 不再硬编码品牌位落点', () => {
    const src = readFileSync(join(SRC, 'components', 'TopNav.tsx'), 'utf8')
    // ⭐⭐ 剥注释 —— 本仓库的纪律是"凡是判断都写进注释", 于是注释里**提到**
    //   某个写法是正常写法 ⇒ 不剥注释就假红 (与 deadCssClassGuard 同款)。
    const code = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
    expect(
      code,
      'TopNav 里出现 jumpToView(\'employees\') ⇒ 品牌位落点又变成第二份口径',
    ).not.toMatch(/jumpToView\(\s*['"]employees['"]\s*\)/)
    expect(
      code,
      'TopNav 没有读 defaultViewOf ⇒ 品牌位落点与注册表脱钩',
    ).toMatch(/defaultViewOf\(/)
  })
})
