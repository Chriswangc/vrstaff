/**
 * ============================================================
 * railCollapsed.test.tsx — 折叠态左栏守卫 (2026-12-15 更新)
 * ============================================================
 *
 * ⭐ 知识库模式收敛后, 左栏只剩 chat / settings 两枚条目。
 *   这里仍守住折叠态的三条性质:
 *   1. 折叠态左栏里没有输入框/整宽块按钮/会话列表本体（溢出的成因不回来）；
 *   2. 每个折叠态条目都有可访问名 (aria-label)；
 *   3. 折叠钮真的能请求展开；展开态会话列表只在设置页里出现。
 *
 * ⭐ 会话列表本体仍由 ConversationRailGroup / Sidebar 提供, 现在挂在设置页。
 *   折叠分支不许把 Sidebar 塞回来的源码约束继续保留。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import ModuleRail from '../src/shell/ModuleRail'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'

vi.mock('../src/api/documents', () => ({
  getDocuments: vi.fn(async () => ({ documents: [] })),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateDocumentPermissions: vi.fn(),
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

const SRC = join(__dirname, '..', 'src')

beforeEach(() => {
  useWorkforceStore.setState({ employees: [] })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
})

function renderRail(over: Partial<React.ComponentProps<typeof ModuleRail>> = {}) {
  const props: React.ComponentProps<typeof ModuleRail> = {
    view: 'chat',
    collapsed: true,
    onCollapsedChange: () => {},
    onNavigate: () => {},
    ...over,
  }
  return render(<ModuleRail {...props} />)
}

describe('折叠态左栏 · 溢出元素数 = 0 (P0-3)', () => {
  it('⭐⭐⭐ 折叠态左栏里**没有输入框**, 也没有整宽块按钮', () => {
    const { container } = renderRail()
    expect(container.querySelectorAll('input').length, '折叠态出现了输入框').toBe(0)
    expect(
      container.querySelectorAll('.ant-btn-block').length,
      '折叠态出现了整宽块按钮',
    ).toBe(0)
    expect(screen.queryByTestId('sidebar-embedded')).toBeNull()
  })

  it('⭐⭐ 折叠态的**每一个**左栏条目都有可访问名', () => {
    const { container } = renderRail()
    const items = [...container.querySelectorAll('.rail-item')]
    expect(items.length, '折叠态把导航全藏了').toBeGreaterThan(0)
    const nameless = items
      .filter((el) => !el.getAttribute('aria-label'))
      .map((el) => el.getAttribute('data-testid') ?? el.className)
    expect(nameless, `这些折叠态条目没有可访问名: ${nameless.join(', ')}`).toEqual([])
  })

  it('⭐⭐ 点折叠钮 ⇒ 左栏请求展开', () => {
    const seen: boolean[] = []
    renderRail({ collapsed: true, onCollapsedChange: (c) => seen.push(c) })
    fireEvent.click(screen.getByLabelText('展开侧栏'))
    expect(seen, '点折叠钮没有请求展开左栏 ⇒ 死按钮').toEqual([false])
  })

  it('⭐ 源码层面: ConversationRailGroup 的折叠分支**不碰** Sidebar', () => {
    const src = readFileSync(join(SRC, 'shell', 'ConversationRailGroup.tsx'), 'utf-8')
    const collapsedBranch = src.slice(src.indexOf('if (collapsed)'))
    expect(collapsedBranch, '折叠分支里没有 collapsed 判定 ⇒ 折叠态不分叉').toContain('if (collapsed)')
    expect(
      collapsedBranch.slice(0, collapsedBranch.indexOf('return (', 10)),
      '折叠分支里渲染了 Sidebar ⇒ 会话列表又被塞进 64px 的栏',
    ).not.toContain('<Sidebar')
  })
})
