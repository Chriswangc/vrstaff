/** 主导航：六个业务域、域内页面与权限过滤。 */

import { describe, expect, it } from 'vitest'
import {
  NAVIGATION_DOMAINS,
  navigationDomainOf,
  visibleNavigation,
  visibleNavigationDomains,
} from '../src/config/navigation'
import { VIEWS, viewPath, type View } from '../src/views'

const ALL_VIEWS = Object.keys(VIEWS) as View[]

describe('业务域主导航', () => {
  it('六个入口保持稳定的产品顺序', () => {
    expect(NAVIGATION_DOMAINS.map((domain) => domain.label)).toEqual([
      '统一概览',
      '设备运维',
      '客户经营',
      '合同与回款',
      '知识与自动化',
      '治理与系统',
    ])
  })

  it('所有页面只属于一个业务域，域内没有重复入口', () => {
    const listed = NAVIGATION_DOMAINS.flatMap((domain) => domain.groups.flatMap((group) => group.items))
    expect(new Set(listed).size).toBe(listed.length)
    expect([...listed].sort()).toEqual([...ALL_VIEWS].sort())
  })

  it('条目文案与路径来自 views.ts，当前页面能解析回所属业务域', () => {
    for (const domain of visibleNavigationDomains(undefined)) {
      for (const group of domain.groups) {
        for (const item of group.items) {
          expect(item.label).toBe(VIEWS[item.view].label)
          expect(item.path).toBe(viewPath(item.view))
          expect(navigationDomainOf(item.view)?.id).toBe(domain.id)
        }
      }
    }
  })
})

describe('权限过滤', () => {
  it('只有设备权限时保留概览、设备域和其他可访问页面', () => {
    const domains = visibleNavigationDomains(['equipment:read'])
    expect(domains.map((domain) => domain.id)).toEqual(['overview', 'equipment', 'automation', 'governance'])
    expect(domains.find((domain) => domain.id === 'equipment')?.views).toEqual([
      'devices',
      'ops-alarms',
      'ops-work-orders',
    ])
  })

  it('只给 ontology:read 时自动化域保留其可访问页面', () => {
    const automation = visibleNavigationDomains(['ontology:read']).find((domain) => domain.id === 'automation')
    expect(automation?.views).toEqual(['chat', 'docs', 'graph', 'ontology', 'alignments'])
  })

  it('没有权限时仍保留公开页面，受保护入口全部隐藏', () => {
    const visible = visibleNavigationDomains([]).flatMap((domain) => domain.views)
    expect(visible).toEqual(['workspace', 'chat', 'docs', 'graph', 'settings', 'extensions'])
  })

  it('兼容平铺消费者：权限过滤不产生空组或重复页面', () => {
    const groups = visibleNavigation(['role:manage'])
    const visible = groups.flatMap((group) => group.items.map((item) => item.view))
    expect(new Set(visible).size).toBe(visible.length)
    expect(visible).toContain('admin')
    expect(visible).not.toContain('tasks')
  })
})
