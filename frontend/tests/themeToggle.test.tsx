/**
 * ============================================================
 * themeToggle.test.tsx — 单主题守卫 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ⚠️ **文件名是历史遗留**: 这个文件原本守的是"主题切换真的翻转一切"
 *   (浅 ⇄ 深 三件套: data-theme 属性 / AntD algorithm / localStorage 持久化)。
 *   2026-10-29 单主题化之后, 它守的是**反过来**的那条:
 *   **不存在主题切换** —— 顶栏没有切换钮、没有第二档、没有持久化。
 *
 * ⭐ 为什么"不存在"也要钉:
 *   一个"能切主题"的开关是那种**一旦出现就会被用起来**的控件 ——
 *   用户切到深色, 然后某个组件的 canvas 色板没跟上, 界面就是两套配色并存。
 *   而单主题的价值恰恰在于"不存在这条路径"。
 *   ⇒ 不靠"没人会去点它"来保证, 而是让守卫断言它**不在**。
 *
 * 守的性质:
 *   1. 顶栏**没有**主题切换钮;
 *   2. 顶栏**没有**六大页面一级导航 (导航面只剩左栏一条);
 *   3. 品牌位与用户菜单仍在 (顶栏是**瘦身为品牌条**, 不是清空);
 *   4. AntD 配置只有 defaultAlgorithm, 主色来自 token 表 (单一真相源)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import { theme as antdTheme } from 'antd'
vi.mock('../src/components/layout/NotificationBell', () => ({ default: () => null }))
import AppHeader from '../src/components/layout/AppHeader'
import { buildThemeConfig } from '../src/theme/antdTheme'
import { tokens } from '../src/theme/tokens.gen'
import { useAuthStore } from '../src/stores/auth'

function renderHeader() {
  return render(
    <AppHeader
      title="AI 工作台"
      collapsed={false}
      narrow={false}
      mobileOpen={false}
      onToggleSidebar={() => {}}
    />,
  )
}

beforeEach(() => {
  useAuthStore.setState({
    user: { id: 'u1', username: 'tester', roles: ['admin'] },
    mustChangePassword: false,
  })
})

describe('⭐ 单主题: 不存在主题切换', () => {
  afterEach(() => {
    cleanup()
  })

  it('⭐ 顶栏**不再有**主题切换钮 —— 单主题 (SPEC §4.2)', () => {
    renderHeader()
    expect(screen.queryByTestId('theme-toggle')).toBeNull()
  })

  it('⭐ 顶栏**不再有**六大页面一级导航 —— 导航面只剩左栏一条', () => {
    renderHeader()
    for (const v of ['employees', 'chat', 'orchestration', 'docs', 'observability', 'approvals']) {
      expect(screen.queryByTestId(`topnav-${v}`), `${v} 不该再有顶栏入口`).toBeNull()
    }
  })

  it('顶栏保留折叠钮、页面标题与用户菜单', () => {
    renderHeader()
    expect(screen.getByTestId('app-header')).toBeTruthy()
    expect(screen.getByTestId('app-header-title').textContent).toBe('AI 工作台')
    expect(screen.getByRole('button', { name: '账号：tester' })).toBeTruthy()
  })
})

describe('AntD 主题配置 (单档)', () => {
  it('⭐ 只有 defaultAlgorithm —— 没有第二档', () => {
    const cfg = buildThemeConfig()
    // antd 的 algorithm 是函数 (derivative), 用恒等比较而不是结构断言
    expect(cfg.algorithm).toBe(antdTheme.defaultAlgorithm)
  })

  it('主色来自 token 表 (单一真相源, 不手抄 hex)', () => {
    expect((buildThemeConfig().token as any).colorPrimary).toBe(tokens.brand)
  })

  it('实心面上的文字取 text-inverse', () => {
    expect((buildThemeConfig().token as any).colorTextLightSolid).toBe(tokens.textInverse)
  })

  it('圆角来自 token 表 (控件 8 / 卡片 12)', () => {
    const token = buildThemeConfig().token as any
    expect(token.borderRadius).toBe(parseFloat(tokens.radiusMd))
    expect(token.borderRadiusLG).toBe(parseFloat(tokens.radiusLg))
  })
})
