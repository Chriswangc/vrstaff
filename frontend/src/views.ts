/**
 * ============================================================
 * views.ts — 视图注册表 (单一真相源)
 * ============================================================
 *
 * ⭐⭐ 2026-10-29 双模块 IA 重塑 (specs/ia-restyle-spec.md) →
 *    ⭐ 2026-12-15 知识库模式布局收敛（知识库 / 虚拟员工仍是两个并列模块）:
 *   ┌ TopNav (细品牌条: 品牌位 + 用户菜单, **无页面导航**) ────────────────────┐
 *   ├ ModuleRail (260px) ┬ Content (主画布, **无页头标题条**) ────┬ Drawer ┐
 *   │ [知识库][虚拟员工] ← 模块切换器 (栏顶, 可切换)            │        │
 *   │  知识库: 会话（对话管理：新建/搜索/历史列表/重命名/删除） │        │
 *   │  虚拟员工: 工位 / 编排 / 审批 / 观测                     │        │
 *   │  ── 底部 ── 设置                                        │        │
 *   │  设置页(知识库侧其余入口): 文档与知识图谱 /              │        │
 *   │  知识与检索（本体 + 检索配置）/ 系统（拓展 + 管理）      │        │
 *   │  ⚠️ 知识库默认主画布(chat 知识问答)不是左栏条目 ——      │        │
 *   │     进对话通过「会话」列表项或「新建会话」              │        │
 *   └────────────────────────────────────────────────────────────┴────────┘
 *
 *   ⚠️ 推翻 2026-10-26 的「三栏 + 六大一级页」(见 specs/brand-restyle-spec.md 顶部标注)。
 *
 *   ⭐ 本文件是**唯一**的导航声明处 —— 组件不得自己硬编码一份页面清单。
 *      视图的三个维度彼此正交:
 *        module = 属于哪个模块 (决定左栏渲染哪几组)
 *        nav    = 它在界面上以什么形态出现 (决定画布/抽屉/左栏条目/设置区)
 *        入口   = 谁点得到它 (左栏静态条目 / 动态列表项 / 画布内页签)
 *
 *   加视图仍然只改这一个文件 + App.tsx 的渲染分支。
 *
 *   ⚠️ 侧栏宽度是**两处**真相 (AntD <Sider width> 是 props 不是 style,
 *      读不到 CSS var), 所以只在本文件里改, 别处别写死数字。
 */

import type { ComponentType } from 'react'
import {
  DashboardOutlined,
  MessageOutlined,
  FolderOutlined,
  ApartmentOutlined,
  ApiOutlined,
  SettingOutlined,
  UnorderedListOutlined,
  CheckSquareOutlined,
  BankOutlined,
  SolutionOutlined,
  AppstoreOutlined,
  DeploymentUnitOutlined,
  MonitorOutlined,
  AuditOutlined,
  TeamOutlined,
  PartitionOutlined,
} from '@ant-design/icons'

/** 侧栏宽度 (px)。改这里即可, 见上方注释。 */
export const SIDER_WIDTH = 260
export const SIDER_COLLAPSED = 64

export type View =
  | 'employees'      // 虚拟员工 · 画布: 全部员工名册卡阵
  | 'chat'           // 知识库 · 画布: 标准 RAG 知识库 (对话检索)
  | 'orchestration'  // 虚拟员工 · 画布: 任务编排 (ActionBus 审计 + 任务台)
  | 'docs'           // 知识库 · 抽屉: 文档预览与管理
  | 'observability'  // 虚拟员工 · 画布: 观测 & 验收
  | 'approvals'      // 虚拟员工 · 画布: 审批中心
  | 'chief'          // 虚拟员工 · 画布: 主管 · 首页
  | 'office'         // 虚拟员工 · 画布: 虚拟办公室 · 卡通场景
  | 'workspace'      // 虚拟员工 · 画布: 员工工作台
  | 'tasks'          // 虚拟员工 · 画布(深链): 任务台 (编排页的一个页签)
  | 'dashboard'      // 虚拟员工 · 画布(深链): 概览大盘 (观测页页签)
  | 'graph'          // 知识库 · 抽屉: 知识图谱 (70vw 宽抽屉)
  | 'ontology'       // 知识库 · 画布: 本体 (术语表 / 图谱 / 数据源)
  | 'settings'       // 设置页: 其余功能入口的分组折叠入口
  | 'extensions'     // 设置页内: 拓展
  | 'admin'          // 设置页内: 管理 (admin 角色)

/** 两大模块。切换器只有这两个入口 (SPEC R1-Q1)。 */
export type Module = 'knowledge' | 'workforce'

/** 模块 id 的**有序**列表 —— 切换器的顺序即导航顺序。 */
export const MODULE_IDS: Module[] = ['knowledge', 'workforce']

/**
 * 视图在界面上的**形态**:
 *   'rail'     = 有**左栏静态条目** (点它换整块画布)
 *   'canvas'   = 主画布, 但入口是**动态列表项**或**画布内页签** (无静态左栏条目)
 *   'drawer'   = 抽屉承载 (点开是右侧抽屉, 不是换画布)
 *   'settings' = 左栏底部设置区
 */
export type NavSlot = 'rail' | 'canvas' | 'drawer' | 'settings'

export interface ViewDef {
  label: string
  icon: ComponentType
  /** 导航形态 (见 NavSlot) */
  nav: NavSlot
  /**
   * 归属模块。
   * `null` = **两个模块共享** (目前只有设置区的拓展/管理)。
   */
  module: Module | null
  /**
   * 需要该**权限码**才显示; 缺省表示所有已登录用户可见。
   *
   * ⭐⭐ 2026-10-30 批次 8-O: 原来是 `requiresRole` (角色名)。
   *   为什么必须换成权限码: 自定义角色在 user.roles 里是 role_<hex12>,
   *   按角色名判 ⇒ 自定义角色**一个视图都看不到**, 而后端是放行的 ——
   *   界面显示的权限与实际生效的权限脱节(这正是 8-M 造出来的功能)。
   *   ⇒ 与后端同口径: 后端按 require_permission(权限码) 判。
   */
  requiresPermission?: string
  /** 页/抽屉标题; 缺省用 label */
  title?: string
}

export const VIEWS: Record<View, ViewDef> = {
  // ---------- 知识库模块 ----------
  chat: {
    label: '标准 RAG 知识库',
    icon: MessageOutlined,
    nav: 'canvas',
    module: 'knowledge',
    title: '标准 RAG 知识库',
  },
  docs: {
    label: '文档',
    icon: FolderOutlined,
    nav: 'drawer',
    module: 'knowledge',
    title: '文档管理',
  },
  graph: {
    label: '知识图谱',
    icon: ApartmentOutlined,
    nav: 'drawer',
    module: 'knowledge',
  },
  ontology: {
    // ⭐ 2026-12-10 本体模块: 知识库的**第三个常驻入口** ——
    //   本体 (术语 / 图谱 / 数据源) 是 AO 旁路部署的语义层, 与「对话检索」
    //   「文档」同属知识库。它进**已有的** knowledge-home 组, 不新开一组
    //   (左栏只减不增)。
    label: '本体',
    icon: PartitionOutlined,
    nav: 'rail',
    module: 'knowledge',
    title: '本体 · 术语与语义图谱',
  },

  // ---------- 虚拟员工模块 ----------
  office: {
    label: '办公室场景',
    icon: BankOutlined,
    nav: 'rail',
    module: 'workforce',
    title: '虚拟办公室',
  },
  chief: {
    // ⭐ 主管不是 EmployeeSpec (编排者非岗位, 进注册表会生成 consult_chief
    //   这类错误工具)。左栏「工位」组的"主管位"由本条目承载, 员工位由名册数据渲染。
    label: '主管',
    icon: SolutionOutlined,
    nav: 'rail',
    module: 'workforce',
    title: '主管 · 首页',
  },
  workspace: {
    label: '员工工作台',
    icon: UnorderedListOutlined,
    nav: 'rail',
    module: 'workforce',
  },
  employees: {
    label: '全部员工',
    icon: AppstoreOutlined,
    nav: 'rail',
    module: 'workforce',
    title: '全部员工',
  },
  orchestration: {
    label: '编排',
    icon: DeploymentUnitOutlined,
    nav: 'rail',
    module: 'workforce',
    title: '任务编排 · Supervisor 多智能体',
  },
  approvals: {
    label: '审批',
    icon: AuditOutlined,
    nav: 'rail',
    module: 'workforce',
    title: '审批中心 · RBAC 分离',
  },
  observability: {
    label: '观测',
    icon: MonitorOutlined,
    nav: 'rail',
    module: 'workforce',
    title: '观测 & 验收面板',
  },
  tasks: {
    // 深链: 由编排页的「任务台」页签进入, App 会把画布渲染成编排页并激活 tasks 页签
    // ⚠️ 注释**不写「第 N 页签」** —— 页签数量会变（编排页现有「审计流水 / 工作流 / 任务台」）,
    //   写死序号就是一处会过期的陈述（此条已实测过期过一次）。
    label: '任务台',
    icon: CheckSquareOutlined,
    nav: 'canvas',
    module: 'workforce',
  },
  dashboard: {
    // 深链: 由观测页页签进入, App 会把画布渲染成观测页并激活 dashboard 页签
    label: '概览',
    icon: DashboardOutlined,
    nav: 'canvas',
    module: 'workforce',
  },

  // ---------- 设置区 (两模块共享) ----------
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
    //   后端的管理台端点本身就是 require_permission("role:manage") /
    //   ("user:manage"), 这里与它们对齐。
    requiresPermission: 'role:manage',
  },
}

/** 模块定义 —— 左栏顶部的两个切换入口。 */
export interface ModuleDef {
  id: Module
  label: string
  icon: ComponentType
  /** 进入该模块时的默认画布 (SPEC US-1) */
  defaultView: View
}

export const MODULES: ModuleDef[] = [
  {
    id: 'knowledge',
    label: '知识库',
    icon: FolderOutlined,
    defaultView: 'chat',
  },
  {
    id: 'workforce',
    label: '虚拟员工',
    icon: TeamOutlined,
    defaultView: 'office',
  },
]

/** 左侧栏分组 —— 决定每个模块渲染哪几组、每组装什么。 */
export type RailList = 'conversations' | 'documents' | 'stations'

export interface RailGroupDef {
  id: string
  module: Module
  title: string
  /**
   * 组内的**动态列表** (由 ModuleRail 渲染)。
   * 未定义 ⇒ 该组只有静态项。
   */
  list?: RailList
  /** 组内的静态入口 —— 点它换整块画布 */
  canvas?: View[]
}

export const RAIL_GROUPS: RailGroupDef[] = [
  // ---------- 知识库：对话管理（会话分组，恢复 master 916d632 原形态） ----------
  // ⭐⭐ 2026-12-15 修正:
  //   · 默认主画布 chat(知识问答) 保持不变，但左栏**不再出现**「标准 RAG 知识库」
  //     这个导航项/标签（它只是对要保留页面的描述）。
  //   · 对话管理回到左栏 —— 原形态是「会话」分组内嵌 Sidebar
  //     (新建会话 / 搜索历史会话 / 历史列表 / 重命名 / 删除)。
  //   · 文档 / 图谱 / 本体 / 检索配置 / 扩展 / 管理 仍在设置页 (SETTINGS_GROUPS)。
  { id: 'conversations', module: 'knowledge', title: '会话', list: 'conversations' },

  // ---------- 虚拟员工：与知识库并列的另一个大模块 ----------
  // ⭐⭐ 2026-12-15 修正: 「知识库」与「虚拟员工」是并列的两个大模块、
  //   可在左栏顶部切换 ⇒ 虚拟员工自己的导航留在本模块左栏里，
  //   不塞进设置页 (设置页只承载知识库侧收进去的入口)。
  { id: 'stations', module: 'workforce', title: '工位', list: 'stations' },
  { id: 'orchestration', module: 'workforce', title: '编排', canvas: ['orchestration'] },
  { id: 'approvals', module: 'workforce', title: '审批', canvas: ['approvals'] },
  { id: 'observability', module: 'workforce', title: '观测', canvas: ['observability'] },
]

/**
 * 动态列表渲染器**负责的视图** (单一真相源: 渲染器与守卫共用这张表)。
 *
 * ⭐ 为什么单独一张表: 列表型入口 (会话 / 文档 / 名册) 的条目是**运行时数据**,
 *   不在 RAIL_GROUPS 里静态列出。守卫要用它机械核对「全部 view id 一个都可达」。
 */
export const LIST_VIEWS: Record<RailList, View[]> = {
  conversations: ['chat'],
  documents: ['docs', 'graph'],
  stations: ['office', 'chief', 'workspace', 'employees'],
}

/** 左栏底部设置区入口（两模块共享）—— 其余功能都从设置页进入。 */
export const SETTINGS_VIEWS: View[] = ['settings']

/**
 * ⭐⭐ 设置页分组（单一真相源）：
 *   知识库模式左栏只保留「会话（对话管理）」+ 底部「设置」，
 *   知识库侧其余功能入口都移进设置页，按组呈现、可折叠展开。
 *   （虚拟员工是与知识库并列的另一个大模块，导航留在自己的模块左栏里，
 *   不归设置页。）
 *
 *   · `list`：动态列表承载的入口（文档与图谱）
 *   · `views`：静态页面入口（点击后切回原画布视图）
 *   · `drawers`：抽屉型入口（名字取自 DRAWER_LABELS）
 *
 *   ⚠️ 会话（对话管理）已回到左栏「会话」分组，不再在设置页重复出现。
 *
 * ⚠️ 这里只声明入口归属，不改动任何被承载页面的实现。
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
    id: 'documents',
    title: '文档与知识图谱',
    description: '文档列表、文档管理与知识图谱',
    list: 'documents',
  },
  {
    id: 'knowledge',
    title: '知识与检索',
    description: '本体与检索配置',
    views: ['ontology'],
    drawers: ['retrieval-config'],
  },
  {
    id: 'system',
    title: '系统',
    description: '拓展与管理',
    views: ['extensions', 'admin'],
  },
]

/**
 * ⭐⭐ 抽屉目的地的**唯一名字出处** (2026-11-19 批次 UX-v3 · PRD F-11)。
 *
 * 为什么名字要住在这里:
 *   「检索配置」这个目的地此前有**三个名字** ——
 *     · 左栏底部: 「全局配置」  (shell/ModuleRail.tsx)
 *     · 对话工具条: 「检索配置」 (components/pages/ChatRetrievalPage.tsx)
 *     · 抽屉标题: 「全局配置」  (components/AppDrawer.tsx)
 *   ⇒ 同一个东西三个名字 ⇒ 用户以为是三样东西 (PRD F-11 证据)。
 *
 * ⭐ 纪律与 VIEWS 一样: **文案只在这里写一份**, 别的文件**只读不存**
 *   (views.ts 是导航唯一真相源; 这里补的是「抽屉目的地」的真相源)。
 *   ⇒ 谁改了名字, 三处一起改; 谁抄了一份, 守卫立刻红。
 *
 * ⚠️ F-11-b (5 种抽屉 kind 全部登记成 nav:'drawer' 的 view) **本批不做**:
 *   那会给注册表加 5 个 view id ⇒ 破「14 个 view id 一个都可达」的红线
 *   ⇒ 需要技术总监单独裁定 (本批在交付报告里记为待裁定)。
 */
export type DrawerDestination =
  | 'document'
  | 'graph'
  | 'retrieval-config'
  | 'notification'
  | 'employee'
  | 'ontology-detail'

export const DRAWER_LABELS: Record<DrawerDestination, string> = {
  document: '文档',
  graph: '知识图谱',
  'retrieval-config': '检索配置',
  notification: '通知',
  employee: '员工详情',
  'ontology-detail': '本体详情',
}

/**
 * ⭐⭐ 画布内页签承载的**深链视图**: 承载它的画布视图 → 深链 view id。
 *
 * ⭐ 为什么这张表是单一真相源 (而不是把 'tasks'/'dashboard' 当普通左栏条目):
 *   这两个 view id 的入口**不是左栏条目**, 而是编排页 / 观测页 里的**页签** ——
 *   画布不变, 只切页签 (SPEC §3.6: "改为跳编排页并激活 tasks 页签")。
 *   而"这个页签的值"与"这个 view id"是**同一个字符串**, 却是两处字面量:
 *   `Segmented` 的 `value` 与 `VIEWS` 的 key。两处各写一遍 ⇒ 迟早漂
 *   (页签改名了, 深链还指向旧值, 表现是"跳过去但页签没激活" —— 静默失效)。
 *   ⇒ 让**页签值从这张表里取**, 两个口径同源, 漂不了。
 *
 * ⭐ 所以可达性契约要把它算进"可达": `tasks` / `dashboard` 的入口是**页签**,
 *   不是左栏条目 —— 不是它们不可达, 是它们的入口长得不一样。
 */
export const CANVAS_TAB_VIEWS = {
  orchestration: 'tasks',
  observability: 'dashboard',
} as const satisfies Partial<Record<View, View>>

/** 取某个视图的标题 */
export function viewTitle(view: View): string {
  return VIEWS[view].title ?? VIEWS[view].label
}

/**
 * 该用户能不能看到此视图。
 *
 * ⭐ 2026-10-30 批次 8-O: 入参从「角色名数组」改成「**权限码数组**」。
 *   后端按权限码判(app/rbac.py::resolve_user_permissions + require_permission),
 *   前端按角色名判 ⇒ 两套口径, 自定义角色必然失效。
 *   ⇒ 现在与后端**同一个口径**: 没有这个权限码就看不见这个视图。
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
 * 该视图是否属于「设置区域」（含设置页本身与其承载的所有知识库侧页面）。
 *
 * 知识库模式下主画布是默认的 chat(知识问答)；其余知识库侧视图
 * （settings / ontology / docs / graph / extensions / admin）都从设置页进入
 * ⇒ 左栏的「设置」入口在这些视图下保持选中。对话管理（会话分组）是左栏
 * 自己的入口，chat 画布本身不属于设置区域；虚拟员工页有自己的左栏导航。
 */
export function isSettingsArea(view: View): boolean {
  return view !== defaultViewOf('knowledge') && moduleOf(view, 'knowledge') === 'knowledge'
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
