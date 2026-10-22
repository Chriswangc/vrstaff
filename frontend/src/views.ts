/**
 * ============================================================
 * views.ts — 视图注册表 (单一真相源)
 * ============================================================
 *
 * 为什么要有这个文件:
 *   此前 `View` 联合类型被**声明了三次** —— LeftNav.tsx:37、navigation.ts:31、
 *   TopBar.tsx 的 PAGE_TITLES, 外加 App.tsx:181-223 的一长串条件渲染分支。
 *   加一个视图要改四处, 漏改任何一处都不会报错, 只会在运行时白屏或
 *   侧栏出现一个点了没反应的条目。viewsRegistry.test.ts 现在会守住这个。
 *
 * 侧栏宽度的单一真相源也在这里:
 *   ⚠️ AntD <Sider width collapsedWidth> 是 **props** 不是 style, 读不到
 *      CSS var, 所以历史上必须"CSS var 和 props 两边同时改"。
 *      现在 Sidebar 宽度只由这里决定, tokens.css 的 --sider-width 仅为
 *      CSS 内部布局参考, 改宽度只需要动本文件。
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
} from '@ant-design/icons'

/** 侧栏宽度 (px)。改这里即可, 见上方注释。 */
export const SIDER_WIDTH = 240
export const SIDER_COLLAPSED = 64

export type View =
  | 'employees'   // 首屏: 员工名册卡阵
  | 'office'      // 虚拟办公室 (全局态势: 谁在动、谁卡着)
  | 'workspace'   // 员工工作台 (需 activeEmployeeId)
  | 'tasks'       // 任务台
  | 'approvals'   // 审批中心
  | 'chat'        // 对话
  | 'dashboard'   // 概览大盘
  | 'docs'        // 知识库
  | 'graph'       // 图谱
  | 'extensions'  // 拓展
  | 'admin'       // 管理

/** 侧栏分区。虚拟员工组在最上面 —— 员工是这套系统的一等对象。 */
export type NavGroup = 'employees' | 'assets' | 'admin'

export interface ViewDef {
  label: string
  icon: ComponentType
  group: NavGroup
  /** 需要该角色才显示; 缺省表示所有已登录用户可见 */
  requiresRole?: string
  /** 参与侧栏渲染。false = 只能被程序化跳转进入 (如 workspace) */
  inSidebar: boolean
  /** TopBar 标题; 缺省用 label */
  title?: string
}

export const VIEWS: Record<View, ViewDef> = {
  employees: {
    label: '员工名册',
    icon: UnorderedListOutlined,
    group: 'employees',
    inSidebar: true,
  },
  office: {
    // ⭐ 名册回答"有谁", 办公室回答"此刻"。两者不是同一个视图的两种排版:
    //   名册是静态清单(一次拉完就够), 办公室是持续刷新的态势页(10s 轮询)。
    label: '虚拟办公室',
    icon: BankOutlined,
    group: 'employees',
    inSidebar: true,
  },
  workspace: {
    label: '员工工作台',
    icon: UnorderedListOutlined,
    group: 'employees',
    // 员工工作台总是从名册/侧栏点进来, 不单独占一个侧栏条目
    inSidebar: false,
  },
  tasks: {
    label: '任务台',
    icon: CheckSquareOutlined,
    group: 'employees',
    inSidebar: true,
  },
  approvals: {
    label: '审批中心',
    icon: CheckSquareOutlined,
    group: 'employees',
    inSidebar: true,
  },
  chat: {
    label: '对话',
    icon: MessageOutlined,
    group: 'assets',
    inSidebar: true,
  },
  dashboard: {
    label: '概览',
    icon: DashboardOutlined,
    group: 'assets',
    inSidebar: true,
  },
  docs: {
    label: '知识库',
    icon: FolderOutlined,
    group: 'assets',
    inSidebar: true,
  },
  graph: {
    label: '图谱',
    icon: ApartmentOutlined,
    group: 'assets',
    inSidebar: true,
  },
  extensions: {
    label: '拓展',
    icon: ApiOutlined,
    group: 'assets',
    inSidebar: true,
  },
  admin: {
    label: '管理',
    icon: SettingOutlined,
    group: 'admin',
    requiresRole: 'admin',
    inSidebar: true,
  },
}

/** 侧栏分区标题 */
export const GROUP_LABELS: Record<NavGroup, string> = {
  employees: '虚拟员工',
  assets: '知识资产',
  admin: '管理',
}

/** 取某个视图的 TopBar 标题 */
export function viewTitle(view: View): string {
  return VIEWS[view].title ?? VIEWS[view].label
}

/** 该角色能否看到此视图 */
export function canSee(view: View, roles: string[] | undefined): boolean {
  const req = VIEWS[view].requiresRole
  if (!req) return true
  return !!roles?.includes(req)
}
