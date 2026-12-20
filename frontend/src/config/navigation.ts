/**
 * config/navigation.ts — 主导航声明 (单一真相源)
 *
 * 分组与顺序住在这里；每个条目的路径、文案和权限码仍从 views.ts 的页面登记表读取。
 * 未具备权限的条目在渲染前就被过滤掉，空分组随之隐藏。
 */

import { VIEWS, canSee, viewPath, type View } from '../views'

export interface NavigationGroupDef {
  id: string
  label: string
  items: View[]
}

export interface NavigationItem {
  view: View
  label: string
  path: string
}

export interface NavigationGroup {
  id: string
  label: string
  items: NavigationItem[]
}

/** 已接入路由的菜单。后续切片新增页面时在对应位置追加视图 id。 */
export const NAVIGATION_GROUPS: NavigationGroupDef[] = [
  { id: 'home', label: '', items: ['workspace'] },
  { id: 'crm', label: '客户经营', items: ['crm-leads', 'crm-lifecycle', 'crm-customers', 'crm-contacts', 'crm-activities', 'crm-opportunities', 'crm-tasks'] },
  { id: 'contracts', label: '合同与回款', items: ['finance-quotes', 'finance-contracts', 'finance-payments', 'approvals', 'approvals-initiated', 'approvals-processed'] },
  { id: 'knowledge-ai', label: '文档与智能', items: ['chat', 'docs', 'intelligence', 'crm-graph'] },
  { id: 'analytics', label: '经营分析', items: ['business-overview'] },
  { id: 'customer-ops', label: '客户运营', items: ['customer-success', 'service-tickets', 'deliveries'] },
  { id: 'ops', label: '设备运维', items: ['devices', 'ops-alarms', 'ops-work-orders'] },
  {
    id: 'semantics',
    label: '知识与语义',
    items: ['graph', 'ontology', 'alignments', 'mechanism', 'draft-import'],
  },
  {
    id: 'system',
    label: '系统管理',
    items: ['tasks', 'observability', 'graph-sync', 'audit-logs', 'settings', 'extensions', 'admin'],
  },
]

/** 按权限码过滤菜单，并移除过滤后为空的分组。 */
export function visibleNavigation(permissions: string[] | undefined): NavigationGroup[] {
  const groups: NavigationGroup[] = []
  for (const group of NAVIGATION_GROUPS) {
    const items = group.items
      .filter((view) => canSee(view, permissions))
      .map((view) => ({ view, label: VIEWS[view].label, path: viewPath(view) }))
    if (items.length > 0) groups.push({ id: group.id, label: group.label, items })
  }
  return groups
}
