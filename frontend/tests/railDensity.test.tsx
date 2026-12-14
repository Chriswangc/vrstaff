/**
 * ============================================================
 * railDensity.test.tsx — 左栏「去冗余 + 密度」守卫
 * ============================================================
 *
 * 对应实现: shell/ModuleRail.tsx / shell/RailGroup.tsx / views.ts / styles/shell.css
 *
 * ⭐ 2026-12-15: 知识库模式左栏只保留一个一级页面与设置入口,
 *   这里守住三条密度性质:
 *   1. 左栏静态条目只有 chat / settings 两枚，且都带图标；
 *   2. 单条目组不渲染组标题（rail-group-title-知识库 不存在）；
 *   3. 窄屏覆盖层三性质不变（overlay 类 / 遮罩 / 忽略折叠态）。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import ModuleRail from '../src/shell/ModuleRail'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { VIEWS } from '../src/views'
import type { View } from '../src/views'

function renderRail(over: Partial<React.ComponentProps<typeof ModuleRail>> = {}) {
  const props: React.ComponentProps<typeof ModuleRail> = {
    view: 'chat',
    collapsed: false,
    onCollapsedChange: () => {},
    onNavigate: () => {},
    ...over,
  }
  return render(<ModuleRail {...props} />)
}

beforeEach(() => {
  useWorkforceStore.setState({ employees: [] })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
})

describe('左栏条目 · 只有两枚且必带图标', () => {
  it('⭐ 条目文案取 VIEWS 注册表 + 每个条目都有图标', () => {
    const { container } = renderRail()
    const items = [...container.querySelectorAll('.rail-item')]
    expect(items.length).toBe(2)
    for (const item of items) {
      expect(item.querySelector('.anticon'), '条目没有图标 ⇒ 文字左缘不齐').toBeTruthy()
    }
    expect(screen.getByTestId('rail-view-chat').textContent).toContain(VIEWS.chat.label)
    expect(screen.getByTestId('rail-settings').textContent).toContain(VIEWS.settings.label)
  })

  it('⭐⭐ 组标题不渲染（单条目组 hideTitle）—— 不存在重复的「知识库」标题', () => {
    renderRail()
    expect(screen.queryByTestId('rail-group-title-知识库')).toBeNull()
    expect(screen.getByTestId('rail-group-知识库')).toBeTruthy()
  })

  it('⭐ 旧分组不在左栏（会话/文档/工位/编排/审批/观测）', () => {
    renderRail()
    for (const t of ['会话', '文档', '工位', '编排', '审批', '观测']) {
      expect(screen.queryByTestId(`rail-group-${t}`), `${t} 组不该再出现在左栏`).toBeNull()
    }
  })

  it('⭐⭐ 点标准 RAG 知识库入口 → onNavigate 收到 chat', () => {
    const seen: View[] = []
    renderRail({ onNavigate: (v) => seen.push(v) })
    screen.getByTestId('rail-view-chat').click()
    expect(seen).toEqual(['chat'])
  })
})

describe('窄屏 · 左栏改成覆盖层', () => {
  it('⭐⭐ overlay ⇒ 左栏挂上覆盖层类 (形态由 CSS 摆成 fixed)', () => {
    renderRail({ overlay: true })
    const rail = screen.getByTestId('module-rail')
    expect(rail.className).toContain('module-rail-overlay')
  })

  it('⭐ 宽屏(overlay=false) ⇒ 左栏**不是**覆盖层', () => {
    renderRail()
    expect(screen.getByTestId('module-rail').className).not.toContain('module-rail-overlay')
  })

  it('⭐⭐ 覆盖层展开 ⇒ 出遮罩; 点遮罩 ⇒ 收起', () => {
    const closed: number[] = []
    renderRail({
      overlay: true,
      overlayOpen: true,
      onOverlayClose: () => closed.push(1),
    })
    expect(screen.getByTestId('module-rail').className).toContain('module-rail-overlay-open')
    const scrim = screen.getByTestId('module-rail-scrim')
    expect(scrim).toBeTruthy()
    scrim.click()
    expect(closed.length, '点遮罩没有收起覆盖层').toBe(1)
  })

  it('⭐ 覆盖层收起时**不出遮罩** (否则画布一直被盖着)', () => {
    renderRail({ overlay: true, overlayOpen: false })
    expect(screen.queryByTestId('module-rail-scrim')).toBeNull()
  })

  it('⭐⭐ 覆盖层形态下**忽略折叠态** (它是按需唤出的, 再折叠一次没意义)', () => {
    renderRail({ collapsed: true, overlay: true })
    const rail = screen.getByTestId('module-rail')
    expect(rail.className).not.toContain('ant-layout-sider-collapsed')
  })
})
