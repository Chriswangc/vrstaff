/**
 * ============================================================
 * views.ts 视图注册表 —— 防"三处声明漂移"
 * ============================================================
 *
 * ⭐ 存在的理由: 重构前 `View` 联合类型在 **三个地方各声明一份**
 *   (LeftNav.tsx / navigation.ts / TopBar.tsx 的 PAGE_TITLES), 外加
 *   App.tsx 一长串条件渲染分支。加一个视图要改四处, 漏改任何一处
 *   都不报错 —— 轻则侧栏出现一个点了没反应的条目, 重则白屏。
 *
 *   现在 VIEWS 是单一真相源, 这条测试守住它。
 */

import { describe, it, expect } from 'vitest'
import { VIEWS, GROUP_LABELS, SIDER_WIDTH, SIDER_COLLAPSED, viewTitle, canSee } from '../src/views'
import type { View, NavGroup } from '../src/views'

/** 项目里应当存在的全部视图(新增视图时同步这里) */
const EXPECTED_VIEWS: View[] = [
  'employees',
  'office',
  'workspace',
  'tasks',
  'approvals',
  'chat',
  'dashboard',
  'docs',
  'graph',
  'extensions',
  'admin',
]

describe('注册表完整性', () => {
  it('VIEWS 覆盖全部 View(不多不少)', () => {
    expect(Object.keys(VIEWS).sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('每个视图都有非空 label 与合法 group', () => {
    for (const [key, def] of Object.entries(VIEWS)) {
      expect(def.label, `${key} 缺 label`).toBeTruthy()
      expect(Object.keys(GROUP_LABELS), `${key} 的 group 非法`).toContain(def.group)
    }
  })

  it('每个 group 都有中文标题', () => {
    for (const g of Object.keys(GROUP_LABELS) as NavGroup[]) {
      expect(GROUP_LABELS[g], `${g} 分组没有标题`).toBeTruthy()
    }
  })

  it('员工相关视图归在 employees 分组(它们是一等对象, 不是配置项)', () => {
    for (const v of ['employees', 'office', 'workspace', 'tasks', 'approvals'] as View[]) {
      expect(VIEWS[v].group, `${v} 不该在 ${VIEWS[v].group} 分组`).toBe('employees')
    }
  })
})

describe('侧栏可见性', () => {
  it('workspace 不单独占侧栏条目(从名册/员工头像点进来)', () => {
    expect(VIEWS.workspace.inSidebar).toBe(false)
  })

  it('管理页需要 admin 角色', () => {
    expect(VIEWS.admin.requiresRole).toBe('admin')
    expect(canSee('admin', ['admin'])).toBe(true)
    expect(canSee('admin', ['editor'])).toBe(false)
    expect(canSee('admin', ['viewer'])).toBe(false)
    expect(canSee('admin', undefined)).toBe(false)
  })

  it('非管理视图对所有已登录角色可见', () => {
    for (const v of EXPECTED_VIEWS) {
      if (v === 'admin') continue
      expect(canSee(v, ['viewer']), `${v} 不该对 viewer 隐藏`).toBe(true)
    }
  })

  it('有 inSidebar 的视图都能在侧栏找到, 反之亦然', () => {
    const inSidebar = EXPECTED_VIEWS.filter((v) => VIEWS[v].inSidebar)
    expect(inSidebar).toContain('employees')
    expect(inSidebar).toContain('docs')
    expect(inSidebar).not.toContain('workspace')
  })
})

describe('标题与布局常量', () => {
  it('viewTitle 回落到 label', () => {
    expect(viewTitle('employees')).toBe(VIEWS.employees.label)
  })

  it('侧栏宽度是单一真相源(不再有 CSS var 与 props 两份各自为政)', () => {
    // AntD <Sider width> 是 props 读不到 CSS var, 历史上必须两边同时改。
    // 现在这两个数只由 views.ts 提供, 组件一律从这里取。
    expect(SIDER_WIDTH).toBeGreaterThan(SIDER_COLLAPSED)
    expect(SIDER_COLLAPSED).toBeGreaterThan(0)
  })
})
