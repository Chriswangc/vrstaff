/**
 * ============================================================
 * views.ts — 页面登记表 (单一真相源)
 * ============================================================
 *
 * ⭐ 2026-12-21 DocCRM 对齐 (specs/doccrm-alignment-refactor-spec.md §6.1, 决策 14 / 16):
 *   「当前在哪个页面」的真相从 App.tsx 的 useState 搬到了 **URL**。
 *   本文件只回答三件事: 有哪些页面 (View)、各自在哪个路径、要哪个权限码才进得去。
 *     · 菜单的分组与顺序 → config/navigation.ts
 *     · 路径与页面组件的绑定 → router/routes.tsx
 *     · 右侧抽屉 (设备详情 / 通知 / 检索配置) 仍由 AppDrawer 承载, 目的地名字只在这里登记
 *
 * ⭐ 与后端同一个口径: 门控按**权限码**, 不按角色名 (app/api/deps.py 现查 role_permissions;
 *   自定义角色的角色名是 role_<hex12>, 按角色名判一个能力都判不出来)。
 *
 * ⚠️ 侧栏宽度 (232 / 收起 64) 在这里登记一次 —— AntD <Sider width> 是 props 不是 style,
 *    读不到 CSS var, 别处别写死数字。
 */

import type { ComponentType } from 'react'
import {
  ApartmentOutlined,
  ApiOutlined,
  AuditOutlined,
  CheckSquareOutlined,
  DashboardOutlined,
  DeploymentUnitOutlined,
  ExperimentOutlined,
  FolderOutlined,
  ImportOutlined,
  ContactsOutlined,
  DollarOutlined,
  FundOutlined,
  ScheduleOutlined,
  TeamOutlined,
  MessageOutlined,
  MonitorOutlined,
  PartitionOutlined,
  SettingOutlined,
  ToolOutlined,
} from '@ant-design/icons'

/** 侧栏宽度 (px)。改这里即可, 见上方注释。 */
export const SIDER_WIDTH = 232
export const SIDER_COLLAPSED = 64

export type View =
  | 'workspace'     // 独立首页 · 工作台
  | 'crm-leads'     // 客户经营 · 线索管理
  | 'crm-lifecycle' // 客户经营 · 公海与去重
  | 'crm-customers' // 客户经营 · 客户管理
  | 'crm-contacts'  // 客户经营 · 联系人
  | 'crm-activities'// 客户经营 · 跟进记录
  | 'crm-opportunities' // 客户经营 · 商机管理
  | 'crm-tasks'     // 客户经营 · 任务管理
  | 'chat'          // 文档与智能 · AI 工作台 (主管 + 专家轨迹)
  | 'tasks'         // 系统管理 · 智能体任务 (任务列表 + 动作账本详情)
  | 'approvals'     // 合同与回款 · 我的待审批 (审批中心)
  | 'approvals-initiated' // 合同与回款 · 我发起的
  | 'approvals-processed' // 合同与回款 · 我已处理的
  | 'finance-quotes' // 合同与回款 · 报价管理
  | 'finance-contracts' // 合同与回款 · 合同管理
  | 'finance-payments' // 合同与回款 · 回款管理
  | 'intelligence'  // 文档与智能 · 业务智能
  | 'crm-graph'     // 文档与智能 · 业务关系图谱
  | 'business-overview' // 经营分析 · 统一经营看板
  | 'customer-success' // 客户运营 · 客户成功与续约
  | 'service-tickets' // 客户运营 · 服务工单
  | 'deliveries'    // 客户运营 · 交付项目
  | 'audit-logs'    // 系统管理 · 操作审计
  | 'graph-sync'    // 系统管理 · 图谱同步
  | 'devices'       // 设备运维 · 设备台账 (详情走 device 抽屉)
  | 'ops-alarms'    // 设备运维 · 报警管理
  | 'ops-work-orders' // 设备运维 · 检修工单
  | 'docs'          // 文档与智能 · 文档资料库
  | 'graph'         // 知识与语义 · 知识图谱
  | 'ontology'      // 知识与语义 · 本体契约 (对象/关系/约束/动作/状态)
  | 'alignments'    // 知识与语义 · 对齐复核 (置信度 / 复核状态)
  | 'mechanism'     // 知识与语义 · 机理规则 (阈值 / 公式 / 故障树)
  | 'draft-import'  // 知识与语义 · AO 离线初稿导入 (草案 + diff)
  | 'observability' // 系统管理 · 审计与观测 (动作账本 / 复核事件 / trace / 评测对照)
  | 'settings'      // 系统管理 · 设置
  | 'extensions'    // 系统管理 · 拓展
  | 'admin'         // 系统管理 · 用户 / 团队 / 角色 (admin 页签, 按 role:manage 开)

export interface ViewDef {
  label: string
  icon: ComponentType
  /** 页面所在的 URL (规约 §6.1)。带页签的页面登记第一个页签的路径。 */
  path: string
  /**
   * 需要该**权限码**才进得去; 缺省表示所有已登录用户可见。
   *
   * ⭐ 与后端同口径: 后端按 require_permission(权限码) 判, 前端按同一个码。
   */
  requiresPermission?: string
  /** 任一权限码命中即可进入（例如公海两种资源的选择性权限）。 */
  anyPermissions?: string[]
  /** 页/抽屉标题; 缺省用 label */
  title?: string
}

export const VIEWS: Record<View, ViewDef> = {
  workspace: {
    label: '工作台',
    icon: DashboardOutlined,
    path: '/workspace',
    title: '工作台',
  },
  // ---------- 客户经营 ----------
  'crm-leads': { label: '线索管理', icon: FundOutlined, path: '/crm/leads', requiresPermission: 'crm:lead:read', title: '线索管理' },
  'crm-lifecycle': { label: '公海与去重', icon: TeamOutlined, path: '/crm/lifecycle', anyPermissions: ['crm:customer:pool:read', 'crm:lead:pool:read'], title: '公海与去重' },
  'crm-customers': { label: '客户管理', icon: ContactsOutlined, path: '/crm/customers', requiresPermission: 'crm:customer:read', title: '客户管理' },
  'crm-contacts': { label: '联系人', icon: ContactsOutlined, path: '/crm/contacts', requiresPermission: 'crm:contact:read', title: '联系人' },
  'crm-activities': { label: '跟进记录', icon: ScheduleOutlined, path: '/crm/activities', requiresPermission: 'crm:activity:read', title: '跟进记录' },
  'crm-opportunities': { label: '商机管理', icon: FundOutlined, path: '/crm/opportunities', requiresPermission: 'crm:opportunity:read', title: '商机管理' },
  'crm-tasks': { label: '任务管理', icon: CheckSquareOutlined, path: '/crm/tasks', requiresPermission: 'crm:task:read', title: '任务管理' },
  // ---------- 文档与智能 ----------
  chat: {
    label: 'AI 工作台',
    icon: MessageOutlined,
    path: '/ai',
    title: 'AI 工作台',
  },
  docs: {
    label: '文档资料库',
    icon: FolderOutlined,
    path: '/documents',
    title: '文档资料库',
  },

  // ---------- 设备运维 ----------
  devices: {
    label: '设备台账',
    icon: DeploymentUnitOutlined,
    path: '/ops/devices',
    requiresPermission: 'equipment:read',
    title: '设备台账',
  },
  'ops-alarms': { label: '报警管理', icon: MonitorOutlined, path: '/ops/alarms', requiresPermission: 'equipment:read', title: '报警管理' },
  'ops-work-orders': { label: '检修工单', icon: ScheduleOutlined, path: '/ops/work-orders', requiresPermission: 'equipment:read', title: '检修工单' },

  // ---------- 知识与语义 ----------
  graph: {
    label: '知识图谱',
    icon: ApartmentOutlined,
    path: '/knowledge-graph',
    title: '知识图谱',
  },
  ontology: {
    label: '本体契约',
    icon: PartitionOutlined,
    path: '/ontology',
    requiresPermission: 'ontology:read',
    title: '本体契约 · 对象与约束',
  },
  alignments: {
    label: '对齐复核',
    icon: ToolOutlined,
    path: '/ontology/alignments',
    requiresPermission: 'ontology:read',
    title: '对齐复核',
  },
  mechanism: {
    label: '机理规则',
    icon: ExperimentOutlined,
    path: '/mechanism',
    requiresPermission: 'equipment:read',
    title: '机理规则',
  },
  'draft-import': {
    label: 'AO 初稿导入',
    icon: ImportOutlined,
    path: '/ontology/draft-import',
    requiresPermission: 'ontology:manage',
    title: 'AO 离线初稿导入',
  },

  // ---------- 合同与回款 ----------
  approvals: {
    label: '我的待审批',
    icon: AuditOutlined,
    path: '/approvals/inbox',
    // ⭐ 2026-12-21 评审修复: 与规约 §6.1 / 后端 /api/approvals/business?kind=inbox 同码。
    requiresPermission: 'approval:inbox:read',
    title: '审批中心',
  },
  'approvals-initiated': { label: '我发起的', icon: AuditOutlined, path: '/approvals/initiated', requiresPermission: 'approval:initiated:read', title: '我发起的审批' },
  'approvals-processed': { label: '我已处理的', icon: AuditOutlined, path: '/approvals/processed', requiresPermission: 'approval:processed:read', title: '我已处理的审批' },
  'finance-quotes': { label: '报价管理', icon: DollarOutlined, path: '/finance/quotes', requiresPermission: 'crm:quote:read', title: '报价管理' },
  'finance-contracts': { label: '合同管理', icon: DollarOutlined, path: '/finance/contracts', requiresPermission: 'crm:contract:read', title: '合同管理' },
  'finance-payments': { label: '回款管理', icon: DollarOutlined, path: '/finance/payments', requiresPermission: 'crm:payment:read', title: '回款管理' },
  intelligence: { label: '业务智能', icon: ExperimentOutlined, path: '/intelligence', requiresPermission: 'crm:intelligence:use', title: '业务智能' },
  'crm-graph': { label: '业务关系图谱', icon: ApartmentOutlined, path: '/graph', requiresPermission: 'graph:read', title: '业务关系图谱' },
  'business-overview': { label: '统一经营看板', icon: DashboardOutlined, path: '/business-overview', requiresPermission: 'bi:overview:read', title: '统一经营看板' },
  'customer-success': { label: '客户成功与续约', icon: ContactsOutlined, path: '/customer-success', requiresPermission: 'ops:success:read', title: '客户成功与续约' },
  'service-tickets': { label: '服务工单', icon: ScheduleOutlined, path: '/service/tickets', requiresPermission: 'ops:ticket:read', title: '服务工单' },
  deliveries: { label: '交付项目', icon: DeploymentUnitOutlined, path: '/delivery', requiresPermission: 'ops:delivery:read', title: '交付项目' },
  'audit-logs': { label: '操作审计', icon: AuditOutlined, path: '/admin/audit-logs', requiresPermission: 'system:audit:read', title: '操作审计' },
  'graph-sync': { label: '图谱同步', icon: ApartmentOutlined, path: '/admin/graph', requiresPermission: 'graph:manage', title: '图谱同步' },

  // ---------- 系统管理 ----------
  tasks: {
    label: '智能体任务',
    icon: CheckSquareOutlined,
    path: '/system/agent-tasks',
    requiresPermission: 'task:read',
    title: '智能体任务',
  },
  observability: {
    label: '审计与观测',
    icon: MonitorOutlined,
    path: '/system/observability',
    requiresPermission: 'audit:read',
    title: '审计与观测',
  },
  settings: {
    label: '设置',
    icon: SettingOutlined,
    path: '/admin/settings',
    title: '设置',
  },
  extensions: {
    label: '拓展',
    icon: ApiOutlined,
    path: '/admin/extensions',
    title: '拓展',
  },
  admin: {
    label: '用户',
    icon: SettingOutlined,
    path: '/admin/users',
    // ⭐ 2026-12-21 评审修复: 三个页签各有权限码 (规约 §6.1: user:manage / team:manage /
    //   role:manage)。菜单按「任一」显示, 具体路由的守卫在 router 里按页签判。
    anyPermissions: ['user:manage', 'team:manage', 'role:manage'],
    title: '用户与角色',
  },
}

/** 管理页每个页签 (路径最后一段) 需要的权限码 (规约 §6.1)。 */
export const ADMIN_TAB_PERMISSIONS: Record<AdminTab, string> = {
  users: 'user:manage',
  teams: 'team:manage',
  roles: 'role:manage',
}

/**
 * 落地页 —— 登录后、以及「品牌位 / 无权限访问」的落点, **单一出处**。
 *
 * ⭐ 2026-12-21 S2: 工作台已上线，登录与无权限访问统一落这里。
 */
export const LANDING_VIEW: View = 'workspace'

/** 管理页 (用户 / 团队 / 角色) 的页签 —— 同一个 View, 路径的最后一段就是页签名。 */
export const ADMIN_TABS = ['users', 'teams', 'roles'] as const
export type AdminTab = (typeof ADMIN_TABS)[number]
export const ADMIN_TAB_LABELS: Record<AdminTab, string> = {
  users: '用户管理',
  teams: '团队管理',
  roles: '角色权限',
}

/**
 * 抽屉目的地的**唯一名字出处**。
 */
export type DrawerDestination =
  | 'document'
  | 'graph'
  | 'retrieval-config'
  | 'notification'
  | 'device'

export const DRAWER_LABELS: Record<DrawerDestination, string> = {
  document: '文档',
  graph: '知识图谱',
  'retrieval-config': '检索配置',
  notification: '通知',
  device: '设备详情',
}

/**
 * 设置页分组（单一真相源）。
 *
 *   · `views`：静态页面入口（跳到对应路径）
 *   · `drawers`：抽屉型入口（名字取自 DRAWER_LABELS）
 */
export interface SettingsGroupDef {
  id: string
  title: string
  description: string
  views?: View[]
  drawers?: DrawerDestination[]
}

export const SETTINGS_GROUPS: SettingsGroupDef[] = [
  {
    id: 'system',
    title: '系统与检索',
    description: '拓展、管理与检索配置',
    views: ['extensions', 'admin'],
    drawers: ['retrieval-config'],
  },
]

/** 取某个视图的标题 */
export function viewTitle(view: View): string {
  return VIEWS[view].title ?? VIEWS[view].label
}

/** 取某个视图的路径 */
export function viewPath(view: View): string {
  return VIEWS[view].path
}

/**
 * 该用户能不能看到此视图。
 *
 * ⭐ 与后端**同一个口径**: 没有这个权限码就看不见这个视图。
 */
export function canSee(view: View, permissions: string[] | undefined): boolean {
  const def = VIEWS[view]
  if (def.anyPermissions?.length) return def.anyPermissions.some((code) => permissions?.includes(code))
  if (!def.requiresPermission) return true
  return !!permissions?.includes(def.requiresPermission)
}

/**
 * 路径 → 视图。按**最长前缀**匹配, 所以 `/ontology/alignments` 不会落回 `ontology`,
 * `/admin/roles` 仍然属于管理页。没有登记的路径返回 null (由调用方决定怎么兜底)。
 */
export function viewOfPath(pathname: string): View | null {
  // 管理页的三个页签各有路径；它们共享同一页面与权限码。
  if (/^\/admin\/(users|teams|roles)(\/|$)/.test(pathname)) return 'admin'
  // ⭐ 2026-12-21 评审修复: 审批详情整页不在菜单里但可直达, 之前落到 null
  //   ⇒ 顶栏显示「页面不存在」。
  if (/^\/approvals\/detail\//.test(pathname)) return 'approvals'
  let best: View | null = null
  for (const v of Object.keys(VIEWS) as View[]) {
    const p = VIEWS[v].path
    if (pathname === p || pathname.startsWith(`${p}/`)) {
      if (!best || p.length > VIEWS[best].path.length) best = v
    }
  }
  return best
}
