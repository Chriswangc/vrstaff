/**
 * navigationConfig.test.ts — 主导航分组与权限过滤守卫
 */

import { describe, it, expect } from 'vitest'
import { NAVIGATION_GROUPS, visibleNavigation } from '../src/config/navigation'
import { VIEWS, viewPath, type View } from '../src/views'

const ALL_VIEWS = Object.keys(VIEWS) as View[]

describe('主导航声明', () => {
  it('分组与顺序为工作台 + 八个业务组', () => {
    expect(NAVIGATION_GROUPS.map((group) => group.label)).toEqual([
      '',
      '客户经营',
      '合同与回款',
      '文档与智能',
      '经营分析',
      '客户运营',
      '设备运维',
      '知识与语义',
      '系统管理',
    ])
  })

  it('35 个现有页面每个恰好出现一次，没有死入口', () => {
    const listed = NAVIGATION_GROUPS.flatMap((group) => group.items)
    expect(new Set(listed).size).toBe(listed.length)
    expect([...listed].sort()).toEqual([...ALL_VIEWS].sort())
  })

  it('条目文案与路径来自 views.ts，不在菜单里另抄一份', () => {
    for (const group of visibleNavigation(undefined)) {
      for (const item of group.items) {
        expect(item.label).toBe(VIEWS[item.view].label)
        expect(item.path).toBe(viewPath(item.view))
      }
    }
  })
})

describe('权限过滤', () => {
  it('只给设备权限时只剩设备组和机理入口，且不保留空分组', () => {
    const groups = visibleNavigation(['equipment:read'])
    expect(groups.map((group) => group.id)).toEqual(['home', 'knowledge-ai', 'ops', 'semantics', 'system'])
    expect(groups.find((group) => group.id === 'ops')?.items.map((item) => item.view)).toEqual(['devices', 'ops-alarms', 'ops-work-orders'])
    expect(groups.find((group) => group.id === 'semantics')?.items.map((item) => item.view)).toEqual([
      'graph',
      'mechanism',
    ])
  })

  it('只给 ontology:read 时只显示语义组中的两个页面', () => {
    const groups = visibleNavigation(['ontology:read'])
    expect(groups.map((group) => group.id)).toEqual(['home', 'knowledge-ai', 'semantics', 'system'])
    expect(groups.find((group) => group.id === 'semantics')?.items.map((item) => item.view)).toEqual([
      'graph',
      'ontology',
      'alignments',
    ])
  })

  it('什么权限都没有时仍保留免权限页面，受保护入口全部隐藏', () => {
    const visible = visibleNavigation([]).flatMap((group) => group.items.map((item) => item.view))
    expect(visible).toEqual(['workspace', 'chat', 'docs', 'graph', 'settings', 'extensions'])
  })

  it('管理页按 role:manage 出现', () => {
    const visible = visibleNavigation(['role:manage']).flatMap((group) => group.items.map((item) => item.view))
    expect(visible).toContain('admin')
    expect(visible).not.toContain('tasks')
  })
})
