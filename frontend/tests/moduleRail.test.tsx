/**
 * moduleRail.test.tsx — 应用左栏守卫 (2026-10-29 双模块 IA 重塑)
 *
 * ⭐ 取代 stationRail.test.tsx: 工位栏组件已退场, 工位组并进了左栏。
 *
 * 守的是左栏的契约:
 *   1. 顶部两个模块入口 (知识库 / 虚拟员工), 切换回调带正确的 module id;
 *   2. **分组随模块整体替换** —— 知识库出「会话/文档」, 虚拟员工出
 *      「工位/编排/审批/观测」(这是"两个模块"的物理体现, 不是两套并排入口);
 *   3. 工位组内: 办公室场景(组首) / 主管 / 名册员工位 / 全部员工;
 *   4. 点击员工位 → onOpenEmployee(员工 id) (由 App 原子切画布 + 带上人);
 *   5. 底部设置区: 全局配置 / 拓展 / 管理(admin 角色才可见);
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

describe('ModuleRail · 模块切换器', () => {
  beforeEach(() => {
    useWorkforceStore.setState({ employees: [] })
    useDrawerStore.setState({ kind: null, payload: {} })
    useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
  })

  it('⭐ 顶部两个模块入口 (知识库 / 虚拟员工)', () => {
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
    const { unmount } = renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('rail-group-会话')).toBeTruthy()
    expect(screen.getByTestId('rail-group-文档')).toBeTruthy()
    expect(screen.queryByTestId('rail-group-工位')).toBeNull()
    unmount()

    renderRail({ module: 'workforce' })
    expect(screen.getByTestId('rail-group-工位')).toBeTruthy()
    expect(screen.getByTestId('rail-group-编排')).toBeTruthy()
    expect(screen.getByTestId('rail-group-审批')).toBeTruthy()
    expect(screen.getByTestId('rail-group-观测')).toBeTruthy()
    expect(screen.queryByTestId('rail-group-会话')).toBeNull()
  })
})

describe('ModuleRail · 工位组', () => {
  beforeEach(() => {
    useWorkforceStore.setState({
      employees: [employee(), employee({ employee_id: 'finance', display_name: '财务专员', status: 'idle' })],
    })
    useDrawerStore.setState({ kind: null, payload: {} })
    useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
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

describe('ModuleRail · 底部设置区', () => {
  beforeEach(() => {
    useWorkforceStore.setState({ employees: [] })
    useDrawerStore.setState({ kind: null, payload: {} })
  })

  it('全局配置 → 开右抽屉 (不换画布)', () => {
    useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
    renderRail({ module: 'knowledge' })
    fireEvent.click(screen.getByTestId('rail-settings-config'))
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })

  it('拓展 / 管理 在设置区 (管理需要 role:manage 权限码)', () => {
    // ⭐⭐ 8-O: 判据从「角色名叫 admin」改成「**有 role:manage 权限码**」——
    //   前端的能力判断现在与后端同一口径(权限码), 角色名只是权限的来源。
    //   ⇒ 自定义角色被授予 role:manage 就该看得见管理台。
    useAuthStore.setState({
      user: { id: 'u1', username: 'u1', roles: ['viewer'], permissions: [] } as any,
    })
    const { unmount } = renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('rail-settings-extensions')).toBeTruthy()
    // 没有 role:manage ⇒ 看不到管理
    expect(screen.queryByTestId('rail-settings-admin')).toBeNull()
    unmount()

    useAuthStore.setState({
      user: { id: 'u1', username: 'u1', roles: ['role_custom'], permissions: ['role:manage'] } as any,
    })
    renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('rail-settings-admin')).toBeTruthy()
  })
})

describe('ModuleRail · 折叠态', () => {
  beforeEach(() => {
    useWorkforceStore.setState({ employees: [employee()] })
    useDrawerStore.setState({ kind: null, payload: {} })
    useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
  })

  it('折叠时只出图标, 不出文字标签', () => {
    renderRail({ module: 'workforce', view: 'office', collapsed: true })
    expect(screen.getByTestId('rail-office-collapsed')).toBeTruthy()
    expect(screen.queryByTestId('rail-office')).toBeNull()
    // 分组**标题**退场 (分组本身仍在 —— 它只是不出标题)
    expect(screen.queryByTestId('rail-group-title-工位')).toBeNull()
    expect(screen.getByTestId('rail-group-工位')).toBeTruthy()
  })
})
