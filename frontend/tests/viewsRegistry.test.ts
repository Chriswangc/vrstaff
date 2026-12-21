/**
 * viewsRegistry.test.ts — URL 页面登记表守卫
 *
 * 每个页面只能有路径、标题与权限码这一份声明；菜单与路由都从登记表读取。
 */

import { describe, it, expect } from 'vitest'
import {
  ADMIN_TABS,
  LANDING_VIEW,
  SETTINGS_GROUPS,
  SIDER_COLLAPSED,
  SIDER_WIDTH,
  VIEWS,
  canSee,
  viewOfPath,
  viewPath,
  viewTitle,
  type View,
} from '../src/views'

const EXPECTED_VIEWS: View[] = [
  'workspace',
  'crm-leads', 'crm-lifecycle', 'crm-customers', 'crm-contacts', 'crm-activities', 'crm-opportunities', 'crm-tasks',
  'chat',
  'tasks',
  'approvals',
  'approvals-initiated', 'approvals-processed',
  'finance-quotes', 'finance-contracts', 'finance-payments',
  'devices',
  'ops-alarms', 'ops-work-orders',
  'intelligence', 'crm-graph', 'business-overview', 'customer-success', 'service-tickets', 'deliveries',
  'audit-logs', 'graph-sync',
  'docs',
  'graph',
  'ontology',
  'alignments',
  'mechanism',
  'draft-import',
  'observability',
  'settings',
  'extensions',
  'admin',
]

describe('页面登记表', () => {
  it('恰好覆盖现有 35 个页面', () => {
    expect(Object.keys(VIEWS).sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('每页都有非空文案、图标与唯一站内路径', () => {
    const paths = Object.values(VIEWS).map((view) => view.path)
    for (const [id, def] of Object.entries(VIEWS)) {
      expect(def.label, `${id} 缺文案`).toBeTruthy()
      expect(def.icon, `${id} 缺图标`).toBeTruthy()
      expect(def.path.startsWith('/'), `${id} 的路径必须是站内绝对路径`).toBe(true)
    }
    expect(new Set(paths).size).toBe(paths.length)
  })

  it('S2 落地页是工作台，侧栏宽度为 232 / 64', () => {
    expect(LANDING_VIEW).toBe('workspace')
    expect(viewPath(LANDING_VIEW)).toBe('/workspace')
    expect(SIDER_WIDTH).toBe(232)
    expect(SIDER_COLLAPSED).toBe(64)
  })
})

describe('路径解析', () => {
  it('每个页面路径都能解析回自己', () => {
    for (const view of EXPECTED_VIEWS) {
      expect(viewOfPath(viewPath(view))).toBe(view)
    }
  })

  it('最长前缀优先：/ontology/alignments 不回落到 /ontology', () => {
    expect(viewOfPath('/ontology/alignments')).toBe('alignments')
    expect(viewOfPath('/ontology/draft-import')).toBe('draft-import')
  })

  it('管理页三个页签及角色详情都归 admin', () => {
    for (const tab of ADMIN_TABS) expect(viewOfPath(`/admin/${tab}`)).toBe('admin')
    expect(viewOfPath('/admin/roles/role-1')).toBe('admin')
  })

  it('路径解析只接收 pathname，未知路径返回 null', () => {
    expect(viewOfPath('/ops/devices')).toBe('devices')
    expect(viewOfPath('/not-registered')).toBeNull()
  })
})

describe('权限码与标题', () => {
  it('门控按权限码，不按角色名', () => {
    expect(canSee('devices', ['equipment:read'])).toBe(true)
    expect(canSee('devices', ['admin'])).toBe(false)
    expect(canSee('admin', ['role:manage'])).toBe(true)
    expect(canSee('admin', ['admin'])).toBe(false)
  })

  it('公开页面不要求权限码', () => {
    for (const view of ['chat', 'docs', 'graph', 'settings', 'extensions'] as View[]) {
      expect(canSee(view, undefined), `${view} 不应被权限隐藏`).toBe(true)
    }
  })

  it('受保护页面没权限时不可见，有对应码时可见', () => {
    expect(canSee('tasks', ['task:read'])).toBe(true)
    expect(canSee('tasks', [])).toBe(false)
    // ⭐ 2026-12-21 评审修复: 待审批入口按规约 §6.1 的 approval:inbox:read 开,
    //   与后端 /api/approvals/business?kind=inbox 同码 (不再是 action:approve)。
    expect(canSee('approvals', ['approval:inbox:read'])).toBe(true)
    expect(canSee('approvals', ['action:approve'])).toBe(false)
    expect(canSee('approvals', ['task:read'])).toBe(false)
  })

  it('管理页三个页签按各自权限码可见 (任一即显示菜单)', () => {
    for (const code of ['user:manage', 'team:manage', 'role:manage']) {
      expect(canSee('admin', [code])).toBe(true)
    }
    expect(canSee('admin', ['task:read'])).toBe(false)
  })

  it('viewTitle 优先 title，否则回落 label', () => {
    expect(viewTitle('ontology')).toBe('本体契约 · 对象与约束')
    expect(viewTitle('graph')).toBe(VIEWS.graph.label)
  })
})

describe('设置页入口表', () => {
  it('仍保留系统与检索一组，入口权限由 canSee 过滤', () => {
    expect(SETTINGS_GROUPS.map((group) => group.id)).toEqual(['system'])
    expect(SETTINGS_GROUPS[0].views).toEqual(['extensions', 'admin'])
    expect(SETTINGS_GROUPS[0].drawers).toEqual(['retrieval-config'])
  })
})
