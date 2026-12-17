/**
 * ============================================================
 * views.ts — 视图注册表 (单一真相源)
 * ============================================================
 *
 * ⭐⭐ 2026-12-16 S5 工业运维工作台 (单模块 IA):
 *   四层架构落地后，前端收敛成**一个**模块（运维工作台），左栏按四组组织：
 *   ┌ TopNav (品牌条: 品牌位 + 用户菜单) ─────────────────────────────────┐
 *   ├ ModuleRail (260px) ┬ Content (主画布) ────────────────────┬ Drawer ┤
 *   │ 会话 (会话列表)      │ 运行: 对话 / 任务台 / 审批中心            │        │
 *   │ 运行: 对话/任务/审批  │ 资产: 设备台账 (+详情抽屉: 拓扑/时序/状态/  │        │
 *   │ 资产: 设备           │       工单/告警) · 知识 (文档/图谱)        │        │
 *   │ 知识: 文档/图谱      │ 语义: 本体契约 / 对齐复核 / 机理规则 /     │        │
 *   │ 语义: 本体契约/对齐/  │       AO 初稿导入                        │        │
 *   │       机理/AO导入    │ 系统: 审计与观测 (动作账本/trace/评测对照)  │        │
 *   │ 系统: 审计与观测     │ 设置: 用户/角色/系统/检索                  │        │
 *   │ ── 底部 ── 设置     │                                         │        │
 *   └─────────────────────┴─────────────────────────────────────────┴────────┘
 *
 *   · 双模块切换器（知识库 / 虚拟员工）随 S5 删除 —— 只剩一个模块 `ops`。
 *   · 旧视图（office / chief / workspace / employees / orchestration / dashboard）
 *     与虚拟办公室、自定义工作流、组织级事实一起退役（计划决策 13）。
 *   · `docs` / `graph` 仍是**抽屉型视图**：左栏点开 = 右侧抽屉，画布不动。
 *   · `devices` 的详情也是抽屉（AppDrawer kind = 'device'）。
 *
 *   本文件是**唯一**的导航声明处 —— 组件不得自己硬编码一份页面清单。
 *
 *   ⚠️ 侧栏宽度是**两处**真相 (AntD <Sider width> 是 props 不是 style,
 *      读不到 CSS var), 所以只在本文件里改, 别处别写死数字。
 */

import type { ComponentType } from 'react'
import {
  ApiOutlined,
  ApartmentOutlined,
  AuditOutlined,
  CheckSquareOutlined,
  CloudDownloadOutlined,
  DeploymentUnitOutlined,
  ExperimentOutlined,
  FolderOutlined,
  ImportOutlined,
  MessageOutlined,
  MonitorOutlined,
  PartitionOutlined,
  SettingOutlined,
  ToolOutlined,
} from '@ant-design/icons'

/** 侧栏宽度 (px)。改这里即可, 见上方注释。 */
export const SIDER_WIDTH = 260
export const SIDER_COLLAPSED = 64

export type View =
  | 'chat'          // 运行 · 对话（主管 + 专家轨迹）
  | 'tasks'         // 运行 · 任务台（任务列表 + 动作账本详情）
  | 'approvals'     // 运行 · 审批中心
  | 'devices'       // 资产 · 设备台账（详情走 device 抽屉）
  | 'docs'          // 资产 · 知识：文档（抽屉型）
  | 'graph'         // 资产 · 知识：知识图谱（抽屉型）
  | 'ontology'      // 语义 · 本体契约（对象/关系/约束/动作/状态）
  | 'alignments'    // 语义 · 对齐复核（置信度 / 复核状态）
  | 'mechanism'     // 语义 · 机理规则（阈值 / 公式 / 故障树）
  | 'draft-import'  // 语义 · AO 离线初稿导入（草案 + diff）
  | 'observability' // 系统 · 审计与观测（动作账本 / 复核事件 / trace / 评测对照）
  | 'settings'      // 设置页
  | 'extensions'    // 设置页内：拓展
  | 'admin'         // 设置页内：管理（admin 角色）

/** 单模块：工业运维工作台。 */
export type Module = 'ops'

/** 模块 id 的**有序**列表 —— 切换器的顺序即导航顺序。 */
export const MODULE_IDS: Module[] = ['ops']

/**
 * 视图在界面上的**形态**:
 *   'rail'     = 有**左栏静态条目** (点它换整块画布)
 *   'drawer'   = 抽屉承载 (点开是右侧抽屉, 不是换画布)
 *   'settings' = 左栏底部设置区
 *
 * ⚠️ 2026-12-16 S5: 旧 `'canvas'` 槽位随双模块布局退役 (当时它表示"主画布但
 *   入口在动态列表/页签")—— 现在会话入口走 `rail` + `LIST_VIEWS.conversations`,
 *   抽屉入口走 `'drawer'`, 没有任何视图再使用 `'canvas'` ⇒ 从联合类型删除。
 */
export type NavSlot = 'rail' | 'drawer' | 'settings'

export interface ViewDef {
  label: string
  icon: ComponentType
  /** 导航形态 (见 NavSlot) */
  nav: NavSlot
  /**
   * 归属模块。
   * `null` = **设置区共享** (设置页 / 拓展 / 管理)。
   */
  module: Module | null
  /**
   * 需要该**权限码**才显示; 缺省表示所有已登录用户可见。
   *
   * ⭐ 与后端同口径: 后端按 require_permission(权限码) 判, 前端按同一个码。
   */
  requiresPermission?: string
  /** 页/抽屉标题; 缺省用 label */
  title?: string
}

export const VIEWS: Record<View, ViewDef> = {
  // ---------- 运行 ----------
  chat: {
    label: '对话',
    icon: MessageOutlined,
    nav: 'rail',
    module: 'ops',
    title: '运维对话',
  },
  tasks: {
    label: '任务台',
    icon: CheckSquareOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'task:read',
    title: '任务台',
  },
  approvals: {
    label: '审批中心',
    icon: AuditOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'action:approve',
    title: '审批中心',
  },

  // ---------- 资产 ----------
  devices: {
    label: '设备台账',
    icon: DeploymentUnitOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'equipment:read',
    title: '设备台账',
  },
  docs: {
    label: '文档',
    icon: FolderOutlined,
    nav: 'drawer',
    module: 'ops',
    title: '文档管理',
  },
  graph: {
    label: '知识图谱',
    icon: ApartmentOutlined,
    nav: 'drawer',
    module: 'ops',
  },

  // ---------- 语义 ----------
  ontology: {
    label: '本体契约',
    icon: PartitionOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'ontology:read',
    title: '本体契约 · 对象与约束',
  },
  alignments: {
    label: '对齐复核',
    icon: ToolOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'ontology:read',
    title: '对齐复核',
  },
  mechanism: {
    label: '机理规则',
    icon: ExperimentOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'equipment:read',
    title: '机理规则',
  },
  'draft-import': {
    label: 'AO 初稿导入',
    icon: ImportOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'ontology:manage',
    title: 'AO 离线初稿导入',
  },

  // ---------- 系统 ----------
  observability: {
    label: '审计与观测',
    icon: MonitorOutlined,
    nav: 'rail',
    module: 'ops',
    requiresPermission: 'audit:read',
    title: '审计与观测',
  },

  // ---------- 设置区 ----------
  settings: {
    label: '设置',
    icon: SettingOutlined,
    nav: 'settings',
    module: null,
    title: '设置',
  },
  extensions: {
    label: '拓展',
    icon: ApiOutlined,
    nav: 'settings',
    module: null,
  },
  admin: {
    label: '管理',
    icon: SettingOutlined,
    nav: 'settings',
    module: null,
    // ⭐ 按权限码开, 不按角色名 —— 自定义角色被授予 role:manage 就该进得来。
    requiresPermission: 'role:manage',
  },
}

/** 模块定义 —— 单模块（运维工作台）。 */
export interface ModuleDef {
  id: Module
  label: string
  icon: ComponentType
  /** 进入该模块时的默认画布 */
  defaultView: View
}

export const MODULES: ModuleDef[] = [
  {
    id: 'ops',
    label: '运维工作台',
    icon: CloudDownloadOutlined,
    defaultView: 'chat',
  },
]

/** 左侧栏分组 —— 四组（运行 / 资产 / 语义 / 系统）+ 会话列表。 */
export type RailList = 'conversations' | 'documents'

export interface RailGroupDef {
  id: string
  module: Module
  title: string
  /**
   * 组内的**动态列表** (由 ModuleRail 渲染)。
   * 未定义 ⇒ 该组只有静态项。
   */
  list?: RailList
  /** 组内的静态入口 —— 点它换整块画布（或开抽屉） */
  canvas?: View[]
}

export const RAIL_GROUPS: RailGroupDef[] = [
  { id: 'conversations', module: 'ops', title: '会话', list: 'conversations' },
  { id: 'run', module: 'ops', title: '运行', canvas: ['chat', 'tasks', 'approvals'] },
  { id: 'assets', module: 'ops', title: '资产', canvas: ['devices'] },
  { id: 'knowledge', module: 'ops', title: '知识', list: 'documents' },
  { id: 'semantics', module: 'ops', title: '语义', canvas: ['ontology', 'alignments', 'mechanism', 'draft-import'] },
  { id: 'system', module: 'ops', title: '系统', canvas: ['observability'] },
]

/**
 * 动态列表渲染器**负责的视图** (单一真相源: 渲染器与守卫共用这张表)。
 */
export const LIST_VIEWS: Record<RailList, View[]> = {
  conversations: ['chat'],
  documents: ['docs', 'graph'],
}

/** 左栏底部设置区入口。 */
export const SETTINGS_VIEWS: View[] = ['settings']

/**
 * 设置页分组（单一真相源）。
 *
 *   · `list`：动态列表承载的入口
 *   · `views`：静态页面入口（点击后切回原画布视图）
 *   · `drawers`：抽屉型入口（名字取自 DRAWER_LABELS）
 */
export interface SettingsGroupDef {
  id: string
  title: string
  description: string
  list?: RailList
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

/** 取某个视图的标题 */
export function viewTitle(view: View): string {
  return VIEWS[view].title ?? VIEWS[view].label
}

/**
 * 该用户能不能看到此视图。
 *
 * ⭐ 与后端**同一个口径**: 没有这个权限码就看不见这个视图。
 */
export function canSee(view: View, permissions: string[] | undefined): boolean {
  const req = VIEWS[view].requiresPermission
  if (!req) return true
  return !!permissions?.includes(req)
}

/**
 * 某个视图属于哪个模块。
 * 设置区视图 (module === null) 归属**当前模块**, 不强制切模块。
 */
export function moduleOf(view: View, current: Module): Module {
  const m = VIEWS[view].module
  return m ?? current
}

/** 某模块的左栏分组 */
export function railGroupsOf(module: Module): RailGroupDef[] {
  return RAIL_GROUPS.filter((g) => g.module === module)
}

/** 某模块的默认画布 */
export function defaultViewOf(module: Module): View {
  return MODULES.find((m) => m.id === module)?.defaultView ?? 'chat'
}

/**
 * 该视图是否属于「设置区域」（设置页本身与其承载的页面）。
 */
export function isSettingsArea(view: View): boolean {
  return view === 'settings' || view === 'extensions' || view === 'admin'
}

/** 设置页承载的全部视图入口（静态 views + 动态 list）。 */
export function settingsHostedViews(): View[] {
  const out = new Set<View>()
  for (const g of SETTINGS_GROUPS) {
    for (const v of g.views ?? []) out.add(v)
    if (g.list) for (const v of LIST_VIEWS[g.list]) out.add(v)
  }
  return [...out]
}
