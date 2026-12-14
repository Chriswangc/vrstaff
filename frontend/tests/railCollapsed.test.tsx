/**
 * ============================================================
 * railCollapsed.test.tsx — 折叠态左栏守卫 (2026-11-19 批次 UX-v3 · 设计 P0-3)
 * ============================================================
 *
 * ⭐⭐ 守的是**折叠态左栏里溢出元素数 = 0** (设计 P0-3 的验收口径)。
 *
 * 缺陷 (设计侧实测): 折叠态(64px)仍然把整个会话列表 (Sidebar) 塞进左栏 ⇒
 *   「新建会话」块级按钮(100% 宽)与搜索框(输入框)都被裁掉 ⇒
 *   **左栏内溢出元素 ≥ 14 个** ⇒ 折叠态根本没法用。
 *
 * ⭐ 2026-12-15 布局调整后:
 *   知识库模式左栏折叠后只剩 2 枚图标条目 (会话（对话管理） + 设置)；
 *   虚拟员工模块折叠后是办公室场景 / 主管 / 员工位图标条目。
 *   ⇒ 同样要求: 无输入框、无整宽块按钮、每枚条目都有可访问名。
 *
 * ⭐ 为什么断言"没有 input / 没有块级按钮"而不是"量宽度":
 *   jsdom **没有布局引擎** ⇒ 量不出宽度 ⇒ 量宽度的断言在单测里恒绿
 *   (判据失明)。真正的像素级复核放在浏览器级。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import ModuleRail from '../src/shell/ModuleRail'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'
import type { EmployeeItem } from '../src/api/tasks'

const SRC = join(__dirname, '..', 'src')

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'it_support',
    display_name: 'IT 服务台',
    title: 'IT 服务台',
    node: 'it_support_employee',
    handoff_targets: [],
    description: '',
    avatar: 'it_support',
    status: 'busy',
    capabilities: [],
    duties: [],
    ...over,
  } as EmployeeItem
}

function renderRail(over: Partial<React.ComponentProps<typeof ModuleRail>> = {}) {
  const props: React.ComponentProps<typeof ModuleRail> = {
    module: 'knowledge',
    view: 'chat',
    activeEmployeeId: null,
    collapsed: true,
    onCollapsedChange: () => {},
    onModuleChange: () => {},
    onNavigate: () => {},
    onOpenEmployee: () => {},
    ...over,
  }
  return render(<ModuleRail {...props} />)
}

beforeEach(() => {
  useWorkforceStore.setState({ employees: [employee()] })
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
})

describe('折叠态左栏 · 溢出元素数 = 0 (P0-3)', () => {
  it('⭐⭐⭐ 折叠态**不渲染**会话列表本体 (只出一枚图标按钮, 点它展开左栏)', () => {
    renderRail({ module: 'knowledge', collapsed: true })
    expect(screen.queryByTestId('sidebar-embedded')).toBeNull()
    expect(screen.queryByTestId('rail-document-manager')).toBeNull()
  })

  it('⭐⭐⭐ 折叠态左栏里**没有输入框**, 也没有整宽块按钮 (溢出的两个成因)', () => {
    const { container } = renderRail({ module: 'knowledge', collapsed: true })
    expect(container.querySelectorAll('input').length, '折叠态出现了输入框 ⇒ 64px 的栏装不下').toBe(0)
    expect(
      container.querySelectorAll('.ant-btn-block').length,
      '折叠态出现了整宽块按钮 ⇒ 64px 的栏装不下',
    ).toBe(0)
  })

  it('⭐⭐ 折叠态知识库只剩两枚图标条目 (对话管理（会话） + 设置)', () => {
    const { container } = renderRail({ module: 'knowledge', collapsed: true })
    const items = [...container.querySelectorAll('.rail-item')]
    expect(items.map((el) => el.getAttribute('data-testid')).sort()).toEqual([
      'rail-conversations-collapsed',
      'rail-settings',
    ])
    // 文字标签退场 (只出图标), 但可访问名不能丢
    expect(container.querySelectorAll('.rail-item-label').length).toBe(0)
  })

  it('⭐⭐ 折叠态的**每一个**左栏条目都有可访问名', () => {
    const { container } = renderRail({ module: 'knowledge', collapsed: true })
    const items = [...container.querySelectorAll('.rail-item')]
    expect(items.length, '左栏一个条目都没有 ⇒ 折叠态把导航全藏了').toBeGreaterThan(0)
    const nameless = items
      .filter((el) => !el.getAttribute('aria-label'))
      .map((el) => el.getAttribute('data-testid') ?? el.className)
    expect(nameless, `这些折叠态条目没有可访问名: ${nameless.join(', ')}`).toEqual([])
  })

  it('⭐⭐ 折叠态虚拟员工条目也都有可访问名 (办公室/主管/员工位)', () => {
    const { container } = renderRail({ module: 'workforce', view: 'office', collapsed: true })
    expect(screen.getByTestId('rail-office-collapsed')).toBeTruthy()
    const items = [...container.querySelectorAll('.rail-item')]
    expect(items.length).toBeGreaterThanOrEqual(3)
    const nameless = items
      .filter((el) => !el.getAttribute('aria-label'))
      .map((el) => el.getAttribute('data-testid') ?? el.className)
    expect(nameless, `这些折叠态条目没有可访问名: ${nameless.join(', ')}`).toEqual([])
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
