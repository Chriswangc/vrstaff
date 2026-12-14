/**
 * moduleRail.test.tsx — 应用左栏守卫 (2026-12-15 知识库模式收敛)
 *
 * 守的是左栏的新契约:
 *   1. 只有两个入口: 「标准 RAG 知识库」(rail-view-chat) 与底部「设置」(rail-settings);
 *   2. 模块切换器、会话/文档/工位/编排/审批/观测分组都不在左栏 (移进设置页);
 *   3. 当前在设置承载的页面 (view !== 'chat') 时, 设置入口保持选中;
 *   4. 折叠态只出图标, 每个条目仍有 aria-label (不能变成无名按钮)。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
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
  return { props, ...render(<ModuleRail {...props} />) }
}

beforeEach(() => {
  useWorkforceStore.setState({ employees: [] })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
})

describe('ModuleRail · 知识库模式只留两个入口', () => {
  it('⭐⭐ 左栏只有「标准 RAG 知识库」与底部「设置」', () => {
    renderRail()
    expect(screen.getByTestId('rail-view-chat')).toBeTruthy()
    expect(screen.getByTestId('rail-settings')).toBeTruthy()

    // 模块切换器与旧分组都已移进设置页
    expect(screen.queryByTestId('module-switch-knowledge')).toBeNull()
    expect(screen.queryByTestId('module-switch-workforce')).toBeNull()
    for (const old of [
      'rail-group-会话',
      'rail-group-文档',
      'rail-group-工位',
      'rail-group-编排',
      'rail-group-审批',
      'rail-group-观测',
      'rail-office',
      'rail-chief',
      'rail-employees',
      'rail-settings-config',
      'rail-settings-extensions',
      'rail-settings-admin',
    ]) {
      expect(screen.queryByTestId(old), `${old} 不应再出现在左栏`).toBeNull()
    }
  })

  it('条目文案来自注册表 (标准 RAG 知识库 / 设置)', () => {
    renderRail()
    expect(screen.getByTestId('rail-view-chat').textContent).toContain(VIEWS.chat.label)
    expect(screen.getByTestId('rail-view-chat').textContent).toContain('标准 RAG 知识库')
    expect(screen.getByTestId('rail-settings').textContent).toContain(VIEWS.settings.label)
  })

  it('点击两个入口 → onNavigate 收到 chat / settings', () => {
    const seen: View[] = []
    renderRail({ onNavigate: (v) => seen.push(v) })
    fireEvent.click(screen.getByTestId('rail-view-chat'))
    fireEvent.click(screen.getByTestId('rail-settings'))
    expect(seen).toEqual(['chat', 'settings'])
  })

  it('⭐ 在 chat 页: 标准 RAG 选中、设置未选中; 在其它页面: 设置选中', () => {
    const first = renderRail({ view: 'chat' })
    expect(screen.getByTestId('rail-view-chat').getAttribute('aria-current')).toBe('page')
    expect(screen.getByTestId('rail-settings').getAttribute('aria-current')).toBeNull()
    first.unmount()

    const second = render(<ModuleRail view="office" collapsed={false} onCollapsedChange={() => {}} onNavigate={() => {}} />)
    expect(screen.getByTestId('rail-settings').getAttribute('aria-current')).toBe('page')
    expect(screen.getByTestId('rail-view-chat').getAttribute('aria-current')).toBeNull()
    second.unmount()

    render(<ModuleRail view="settings" collapsed={false} onCollapsedChange={() => {}} onNavigate={() => {}} />)
    expect(screen.getByTestId('rail-settings').getAttribute('aria-current')).toBe('page')
  })
})

describe('ModuleRail · 折叠态', () => {
  it('折叠时只出图标, 不出文字标签, 且每个条目都有 aria-label', () => {
    const { container } = renderRail({ collapsed: true })
    expect(container.querySelectorAll('.rail-item-label').length).toBe(0)
    const items = [...container.querySelectorAll('.rail-item')]
    expect(items.length).toBe(2)
    for (const el of items) {
      expect(el.getAttribute('aria-label'), '折叠态条目缺可访问名').toBeTruthy()
    }
    expect(screen.getByTestId('rail-view-chat').querySelector('.anticon')).toBeTruthy()
    expect(screen.getByTestId('rail-settings').querySelector('.anticon')).toBeTruthy()
  })

  it('点击折叠钮 → onCollapsedChange 收到展开请求 (false)', () => {
    const seen: boolean[] = []
    renderRail({ collapsed: true, onCollapsedChange: (c) => seen.push(c) })
    const btn = screen.getByLabelText('展开侧栏')
    fireEvent.click(btn)
    expect(seen).toEqual([false])
  })
})
