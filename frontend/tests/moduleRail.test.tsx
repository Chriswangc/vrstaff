/**
 * moduleRail.test.tsx — 应用左栏守卫 (知识库 / 虚拟员工双模块可切换)
 *
 * 守的是左栏的契约 (2026-12-15 布局调整后):
 *   1. 顶部两个模块入口 (知识库 / 虚拟员工), 切换回调带正确的 module id;
 *   2. **分组随模块整体替换** —— 知识库只有「会话（对话管理）」分组
 *      (内嵌 Sidebar: 新建会话 / 搜索 / 历史列表), **不出现**「标准 RAG 知识库」
 *      这个导航项；虚拟员工出「工位 / 编排 / 审批 / 观测」;
 *   3. 工位组内: 办公室场景(组首) / 主管 / 名册员工位 / 全部员工;
 *   4. 点击员工位 → onOpenEmployee(员工 id) (由 App 原子切画布 + 带上人);
 *   5. 底部只有一枚「设置」入口 (两模块共享), 只对知识库侧页面/设置页高亮;
 *   6. 折叠态只出图标, 不出文字。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import ModuleRail from '../src/shell/ModuleRail'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'
import type { EmployeeItem } from '../src/api/tasks'
import type { Module, View } from '../src/views'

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
    collapsed: false,
    onCollapsedChange: () => {},
    onModuleChange: () => {},
    onNavigate: () => {},
    onOpenEmployee: () => {},
    ...over,
  }
  return { props, ...render(<ModuleRail {...props} />) }
}

beforeEach(() => {
  useWorkforceStore.setState({ employees: [] })
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
})

describe('ModuleRail · 模块切换器', () => {
  it('⭐ 顶部两个模块入口 (知识库 / 虚拟员工) 并列可切换', () => {
    renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('module-switch-knowledge')).toBeTruthy()
    expect(screen.getByTestId('module-switch-workforce')).toBeTruthy()
  })

  it('⭐ 点击另一个模块 → onModuleChange 收到正确的 module id', () => {
    const seen: Module[] = []
    renderRail({ module: 'knowledge', onModuleChange: (m) => seen.push(m) })
    fireEvent.click(screen.getByTestId('module-switch-workforce'))
    expect(seen).toEqual(['workforce'])
  })

  it('⭐⭐ 分组随模块**整体替换** (不是两套入口并排)', () => {
    const { container, unmount } = renderRail({ module: 'knowledge' })
    // 知识库模式: 只有「会话」分组（对话管理），不再出现「标准 RAG 知识库」导航项
    expect(screen.getByTestId('rail-group-会话')).toBeTruthy()
    expect(screen.getByTestId('sidebar-embedded')).toBeTruthy()
    expect(screen.queryByTestId('rail-view-chat')).toBeNull()
    expect(container.textContent ?? '').not.toContain('标准 RAG 知识库')
    expect(screen.queryByTestId('rail-group-工位')).toBeNull()
    expect(screen.queryByTestId('rail-view-orchestration')).toBeNull()
    expect(screen.queryByTestId('rail-group-文档')).toBeNull()
    unmount()

    renderRail({ module: 'workforce' })
    // 虚拟员工模式: 自己的导航分组都在, 知识库的入口不出现
    expect(screen.getByTestId('rail-group-工位')).toBeTruthy()
    expect(screen.getByTestId('rail-group-编排')).toBeTruthy()
    expect(screen.getByTestId('rail-group-审批')).toBeTruthy()
    expect(screen.getByTestId('rail-group-观测')).toBeTruthy()
    expect(screen.queryByTestId('rail-view-chat')).toBeNull()
    expect(screen.queryByTestId('rail-group-会话')).toBeNull()
    expect(screen.queryByTestId('sidebar-embedded')).toBeNull()
  })
})

describe('ModuleRail · 对话管理（会话分组，恢复 master 原形态）', () => {
  it('⭐⭐ 左栏「会话」分组内嵌 Sidebar: 新建会话 + 搜索历史会话 + 历史列表', () => {
    renderRail({ module: 'knowledge', view: 'chat' })
    expect(screen.getByTestId('rail-group-会话')).toBeTruthy()
    expect(screen.getByTestId('rail-group-title-会话')).toBeTruthy()
    const sidebar = screen.getByTestId('sidebar-embedded')
    expect(sidebar).toBeTruthy()
    expect(screen.getByRole('button', { name: /新建会话/ })).toBeTruthy()
    expect(screen.getByPlaceholderText('搜索历史会话')).toBeTruthy()
  })

  it('⭐ 沉浸滚动类只挂在带会话列表的左栏（知识库），虚拟员工左栏不受影响', () => {
    const kb = renderRail({ module: 'knowledge' })
    expect(
      kb.container.querySelector('.module-rail-body-immersive'),
      '知识库左栏主体应带沉浸滚动类（隐藏滚动条）',
    ).toBeTruthy()
    kb.unmount()

    const wf = renderRail({ module: 'workforce' })
    expect(
      wf.container.querySelector('.module-rail-body-immersive'),
      '虚拟员工左栏不应被隐藏滚动条（本次只改会话区域）',
    ).toBeNull()
    wf.unmount()
  })

  it('⭐⭐ 在非对话画布上点「新建会话」→ onNavigate(chat) 切回默认主画布', () => {
    const seen: View[] = []
    renderRail({ module: 'knowledge', view: 'settings', onNavigate: (v) => seen.push(v) })
    fireEvent.click(screen.getByRole('button', { name: /新建会话/ }))
    expect(seen).toEqual(['chat'])
  })
})

describe('ModuleRail · 工位组', () => {
  beforeEach(() => {
    useWorkforceStore.setState({
      employees: [employee(), employee({ employee_id: 'finance', display_name: '财务专员', status: 'idle' })],
    })
  })

  it('⭐ 组首是「办公室场景」, 下面是主管 / 名册员工位 / 全部员工', () => {
    renderRail({ module: 'workforce', view: 'office' })
    expect(screen.getByTestId('rail-office')).toBeTruthy()
    expect(screen.getByTestId('rail-chief')).toBeTruthy()
    expect(screen.getByTestId('rail-employee-it_support')).toBeTruthy()
    expect(screen.getByTestId('rail-employee-finance')).toBeTruthy()
    expect(screen.getByTestId('rail-employees')).toBeTruthy()
  })

  it('⭐ 点击员工位 → onOpenEmployee(员工 id)', () => {
    const seen: string[] = []
    renderRail({ module: 'workforce', view: 'office', onOpenEmployee: (id) => seen.push(id) })
    fireEvent.click(screen.getByTestId('rail-employee-it_support'))
    expect(seen).toEqual(['it_support'])
  })

  it('点击主管位 / 办公室场景 → onNavigate 收到正确的 view', () => {
    const seen: View[] = []
    renderRail({ module: 'workforce', view: 'office', onNavigate: (v) => seen.push(v) })
    fireEvent.click(screen.getByTestId('rail-chief'))
    fireEvent.click(screen.getByTestId('rail-office'))
    expect(seen).toEqual(['chief', 'office'])
  })
})

describe('ModuleRail · 底部设置入口', () => {
  it('⭐ 两模块都只有一枚「设置」入口, 点它 → onNavigate 收到 settings', () => {
    const seen: View[] = []
    const { unmount } = renderRail({ module: 'knowledge', view: 'chat', onNavigate: (v) => seen.push(v) })
    fireEvent.click(screen.getByTestId('rail-settings'))
    expect(seen).toEqual(['settings'])
    unmount()

    renderRail({ module: 'workforce', view: 'office', onNavigate: (v) => seen.push(v) })
    expect(screen.getByTestId('rail-settings')).toBeTruthy()
    fireEvent.click(screen.getByTestId('rail-settings'))
    expect(seen).toEqual(['settings', 'settings'])
  })

  it('⭐ 设置入口只对设置区域高亮: chat / 虚拟员工页不高亮, 设置页/本体/拓展高亮', () => {
    const active = () =>
      screen.getByTestId('rail-settings').getAttribute('aria-current') === 'page'

    const { unmount: u1 } = renderRail({ module: 'knowledge', view: 'chat' })
    expect(active()).toBe(false)
    u1()

    const { unmount: u2 } = renderRail({ module: 'knowledge', view: 'settings' })
    expect(active()).toBe(true)
    u2()

    const { unmount: u3 } = renderRail({ module: 'knowledge', view: 'ontology' })
    expect(active()).toBe(true)
    u3()

    const { unmount: u4 } = renderRail({ module: 'workforce', view: 'office' })
    expect(active()).toBe(false)
    u4()

    const { unmount: u5 } = renderRail({ module: 'workforce', view: 'orchestration' })
    expect(active()).toBe(false)
    u5()

    renderRail({ module: 'workforce', view: 'extensions' })
    expect(active()).toBe(true)
  })

  it('⭐ 旧设置区多入口已退场 (检索配置/拓展/管理收进设置页, 不在左栏)', () => {
    renderRail({ module: 'knowledge', view: 'chat' })
    expect(screen.queryByTestId('rail-settings-config')).toBeNull()
    expect(screen.queryByTestId('rail-settings-extensions')).toBeNull()
    expect(screen.queryByTestId('rail-settings-admin')).toBeNull()
  })
})

describe('ModuleRail · 折叠态', () => {
  beforeEach(() => {
    useWorkforceStore.setState({ employees: [employee()] })
  })

  it('折叠时只出图标, 不出文字标签 (虚拟员工)', () => {
    renderRail({ module: 'workforce', view: 'office', collapsed: true })
    expect(screen.getByTestId('rail-office-collapsed')).toBeTruthy()
    expect(screen.queryByTestId('rail-office')).toBeNull()
    // 分组**标题**退场 (分组本身仍在 —— 它只是不出标题)
    expect(screen.queryByTestId('rail-group-title-工位')).toBeNull()
    expect(screen.getByTestId('rail-group-工位')).toBeTruthy()
  })

  it('折叠时对话管理与设置入口只剩图标, 但 aria-label 仍可访问', () => {
    const expanded: boolean[] = []
    renderRail({
      module: 'knowledge',
      view: 'chat',
      collapsed: true,
      onCollapsedChange: (c) => expanded.push(c),
    })
    const conv = screen.getByTestId('rail-conversations-collapsed')
    const settings = screen.getByTestId('rail-settings')
    expect(conv.getAttribute('aria-label')).toBe('会话')
    expect(settings.getAttribute('aria-label')).toBe('设置')
    expect(conv.querySelector('.rail-item-label')).toBeNull()
    expect(settings.querySelector('.rail-item-label')).toBeNull()
    // 点折叠态的对话管理图标 ⇒ 展开左栏
    fireEvent.click(conv)
    expect(expanded).toEqual([false])
  })
})
