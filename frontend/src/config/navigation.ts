/**
 * 主导航声明：六个业务域 -> 域内页面组。
 *
 * 页面路径与权限仍只登记在 views.ts。侧栏展示业务域，进入域后由页面内导航展示
 * 具体页面；这样未授权页面无需先出现再隐藏，长菜单也不会压过业务内容。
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

export interface NavigationDomainDef {
  id: string
  label: string
  description: string
  groups: NavigationGroupDef[]
}

export interface NavigationDomain {
  id: string
  label: string
  description: string
  entryView: View
  groups: NavigationGroup[]
  views: View[]
}

export const NAVIGATION_DOMAINS: NavigationDomainDef[] = [
  {
    id: 'overview',
    label: '统一概览',
    description: '设备、经营、任务与审批的共同入口',
    groups: [{ id: 'home', label: '', items: ['workspace'] }],
  },
  {
    id: 'equipment',
    label: '设备运维',
    description: '设备状态、报警与检修工单',
    groups: [{ id: 'ops', label: '运行与检修', items: ['devices', 'ops-alarms', 'ops-work-orders'] }],
  },
  {
    id: 'customer',
    label: '客户经营',
    description: '客户、机会、交付与经营分析',
    groups: [
      {
        id: 'crm',
        label: '客户与机会',
        items: ['crm-leads', 'crm-lifecycle', 'crm-customers', 'crm-contacts', 'crm-activities', 'crm-opportunities', 'crm-tasks'],
      },
      { id: 'customer-ops', label: '客户运营', items: ['customer-success', 'service-tickets', 'deliveries'] },
      { id: 'analytics', label: '经营分析', items: ['business-overview'] },
    ],
  },
  {
    id: 'finance',
    label: '合同与回款',
    description: '报价、合同、回款与业务审批',
    groups: [
      {
        id: 'contracts',
        label: '交易与审批',
        items: ['finance-quotes', 'finance-contracts', 'finance-payments', 'approvals', 'approvals-initiated', 'approvals-processed'],
      },
    ],
  },
  {
    id: 'automation',
    label: '知识与自动化',
    description: '智能体、文档、语义与关系图谱',
    groups: [
      { id: 'knowledge-ai', label: '工作与知识', items: ['chat', 'docs', 'intelligence', 'crm-graph'] },
      { id: 'semantics', label: '语义与机理', items: ['graph', 'ontology', 'alignments', 'mechanism', 'draft-import'] },
    ],
  },
  {
    id: 'governance',
    label: '治理与系统',
    description: '任务、审计、观测与系统配置',
    groups: [
      {
        id: 'system',
        label: '运行与治理',
        items: ['tasks', 'observability', 'graph-sync', 'audit-logs', 'settings', 'extensions', 'admin'],
      },
    ],
  },
]

/** 兼容旧消费者的平铺分组；新界面使用 visibleNavigationDomains。 */
export const NAVIGATION_GROUPS: NavigationGroupDef[] = NAVIGATION_DOMAINS.flatMap((domain) => domain.groups)

function visibleGroups(groups: NavigationGroupDef[], permissions: string[] | undefined): NavigationGroup[] {
  return groups
    .map((group) => ({
      id: group.id,
      label: group.label,
      items: group.items
        .filter((view) => canSee(view, permissions))
        .map((view) => ({ view, label: VIEWS[view].label, path: viewPath(view) })),
    }))
    .filter((group) => group.items.length > 0)
}

export function visibleNavigation(permissions: string[] | undefined): NavigationGroup[] {
  return visibleGroups(NAVIGATION_GROUPS, permissions)
}

export function visibleNavigationDomains(permissions: string[] | undefined): NavigationDomain[] {
  return NAVIGATION_DOMAINS.flatMap((domain) => {
    const groups = visibleGroups(domain.groups, permissions)
    const views = groups.flatMap((group) => group.items.map((item) => item.view))
    return views.length === 0
      ? []
      : [{ id: domain.id, label: domain.label, description: domain.description, entryView: views[0], groups, views }]
  })
}

export function navigationDomainOf(view: View | null): NavigationDomainDef | undefined {
  if (!view) return undefined
  return NAVIGATION_DOMAINS.find((domain) => domain.groups.some((group) => group.items.includes(view)))
}
