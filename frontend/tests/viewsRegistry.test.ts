/**
 * ============================================================
 * views.ts 视图注册表 —— 导航 IA 守卫 (2026-10-29 双模块, 2026-12-15 知识库模式收敛)
 * ============================================================
 *
 * ⭐ 存在的理由: `View` 联合类型历史上曾在三处各声明一份, 漏改任何一处
 *   都不报错, 只会在运行时白屏或导航出现死条目。VIEWS 是单一真相源,
 *   这条测试守住它。
 *
 * ⭐⭐ 2026-12-15 「知识库模式只留标准 RAG 知识库 + 设置」:
 *   · 左栏 (RAIL_GROUPS) 只保留 knowledge-home = ['chat'] 一个一级入口；
 *   · 底部设置区 (SETTINGS_VIEWS) 只有 'settings' 一个入口；
 *   · 其余全部页面入口收进设置页的 SETTINGS_GROUPS（可分组折叠）。
 *
 * ⭐⭐⭐ 本守卫必须能**自己红** —— 它断言的是"注册表、左栏分组表、
 *   设置页分组表三者的可达性并集与注册表完全一致"，漏声明任何一处都会红。
 */

import { describe, it, expect } from 'vitest'
import {
  VIEWS,
  MODULES,
  RAIL_GROUPS,
  LIST_VIEWS,
  SETTINGS_VIEWS,
  SETTINGS_GROUPS,
  CANVAS_TAB_VIEWS,
  DRAWER_LABELS,
  MODULE_IDS,
  viewTitle,
  canSee,
  moduleOf,
  railGroupsOf,
  defaultViewOf,
  isSettingsArea,
  settingsHostedViews,
  SIDER_WIDTH,
  SIDER_COLLAPSED,
} from '../src/views'
import type { View, NavSlot, Module } from '../src/views'

/** 项目里应当存在的全部视图(新增视图时同步这里) */
const EXPECTED_VIEWS: View[] = [
  // 知识库模块
  'chat',
  'docs',
  'graph',
  'ontology',
  // 虚拟员工模块
  'office',
  'chief',
  'workspace',
  'employees',
  'orchestration',
  'approvals',
  'observability',
  'tasks',
  'dashboard',
  // 设置区
  'settings',
  'extensions',
  'admin',
]

const VALID_SLOTS: NavSlot[] = ['rail', 'canvas', 'drawer', 'settings']

describe('注册表完整性', () => {
  it('VIEWS 覆盖全部 View(不多不少)', () => {
    expect(Object.keys(VIEWS).sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('每个视图都有非空 label、图标与合法 nav 槽位', () => {
    for (const [key, def] of Object.entries(VIEWS)) {
      expect(def.label, `${key} 缺 label`).toBeTruthy()
      expect(def.icon, `${key} 缺 icon`).toBeTruthy()
      expect(VALID_SLOTS, `${key} 的 nav 非法`).toContain(def.nav)
    }
  })

  it('每个 nav 槽位都至少有一个视图(空槽位=死代码)', () => {
    for (const slot of VALID_SLOTS) {
      const vs = EXPECTED_VIEWS.filter((v) => VIEWS[v].nav === slot)
      expect(vs.length, `${slot} 槽位为空`).toBeGreaterThan(0)
    }
  })
})

describe('双模块归属', () => {
  it('每个视图都声明了归属模块, 或明确是两模块共享的设置区', () => {
    for (const [key, def] of Object.entries(VIEWS)) {
      if (def.nav === 'settings') {
        expect(def.module, `${key} 是设置区 ⇒ 应为 null (两模块共享)`).toBeNull()
      } else {
        expect(MODULE_IDS, `${key} 的 module 非法`).toContain(def.module)
      }
    }
  })

  it('模块只有两个: 知识库 / 虚拟员工', () => {
    expect(MODULE_IDS).toEqual(['knowledge', 'workforce'])
    expect(MODULES.map((m) => m.id)).toEqual(MODULE_IDS)
    expect(MODULES.map((m) => m.label)).toEqual(['知识库', '虚拟员工'])
  })

  it('⭐ 每个模块的默认画布是它自己的视图(切模块不会切到别的模块的画布)', () => {
    expect(defaultViewOf('knowledge')).toBe('chat')
    expect(defaultViewOf('workforce')).toBe('office')
    for (const m of MODULE_IDS) {
      const v = defaultViewOf(m)
      expect(VIEWS[v].module, `${m} 的默认画布 ${v} 不属于本模块`).toBe(m)
    }
  })

  it('设置区视图不强制切模块 (moduleOf 对 null 归属回落当前模块)', () => {
    expect(moduleOf('settings', 'knowledge')).toBe('knowledge')
    expect(moduleOf('settings', 'workforce')).toBe('workforce')
    expect(moduleOf('extensions', 'knowledge')).toBe('knowledge')
    expect(moduleOf('admin', 'workforce')).toBe('workforce')
    // 有明确归属的视图会切模块
    expect(moduleOf('office', 'knowledge')).toBe('workforce')
    expect(moduleOf('chat', 'workforce')).toBe('knowledge')
  })
})

describe('左栏 + 设置页可达性契约', () => {
  /**
   * ⭐ 可达集合 = 四路入口的并集:
   *   ① 左栏静态项 (RAIL_GROUPS[].canvas) —— 只剩 chat
   *   ② 左栏底部设置区 (SETTINGS_VIEWS) —— 只剩 settings
   *   ③ 设置页分组 (SETTINGS_GROUPS): 静态 views + 动态 list (LIST_VIEWS)
   *   ④ 画布内页签 (CANVAS_TAB_VIEWS) —— 深链视图 tasks / dashboard
   */
  function reachableViews(): Set<View> {
    const reachable = new Set<View>()
    for (const g of RAIL_GROUPS) {
      for (const v of g.canvas ?? []) reachable.add(v)
    }
    for (const v of SETTINGS_VIEWS) reachable.add(v)
    for (const g of SETTINGS_GROUPS) {
      for (const v of g.views ?? []) reachable.add(v)
      if (g.list) for (const v of LIST_VIEWS[g.list]) reachable.add(v)
    }
    for (const v of Object.values(CANVAS_TAB_VIEWS)) reachable.add(v)
    return reachable
  }

  it('⭐⭐ 16 个 view id 一个都可达 —— 左栏 + 设置页分组 + 页签深链', () => {
    const reachable = reachableViews()
    const missing = EXPECTED_VIEWS.filter((v) => !reachable.has(v))
    expect(missing, `这些视图没有任何入口 ⇒ 死条目: ${missing.join(', ')}`).toEqual([])
  })

  it('可达集合与注册表**完全一致**(不多不少 —— 多了说明表里有幽灵视图)', () => {
    expect([...reachableViews()].sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('⭐ 知识库模式左栏只有一个一级入口: 标准 RAG 知识库 (chat)', () => {
    expect(VIEWS.chat.label).toBe('标准 RAG 知识库')
    expect(railGroupsOf('knowledge').map((g) => g.id)).toEqual(['knowledge-home'])
    const home = railGroupsOf('knowledge').find((g) => g.id === 'knowledge-home')!
    expect(home.canvas).toEqual(['chat'])
    expect(home.list, 'knowledge-home 是静态入口组, 不该带动态列表').toBeUndefined()
    // 虚拟员工模块不再有左栏分组 —— 它的入口全部在设置页
    expect(railGroupsOf('workforce')).toEqual([])
  })

  it('⭐ 左栏底部设置区只剩一个设置入口', () => {
    expect(SETTINGS_VIEWS).toEqual(['settings'])
    expect(VIEWS.settings.nav).toBe('settings')
    expect(VIEWS.settings.module).toBeNull()
    expect(VIEWS.settings.label).toBe('设置')
  })

  it('⭐⭐ 设置页分组声明完整且自洽', () => {
    expect(SETTINGS_GROUPS.map((g) => g.id)).toEqual([
      'conversations',
      'documents',
      'knowledge',
      'workforce',
      'system',
    ])
    for (const g of SETTINGS_GROUPS) {
      expect(g.title, `分组 ${g.id} 缺标题`).toBeTruthy()
      expect(g.description, `分组 ${g.id} 缺说明`).toBeTruthy()
      if (g.list) {
        expect(LIST_VIEWS[g.list], `分组 ${g.id} 的列表 ${g.list} 未登记`).toBeTruthy()
      }
      for (const v of g.views ?? []) {
        expect(VIEWS[v], `分组 ${g.id} 里的视图 ${v} 未登记`).toBeTruthy()
      }
      for (const d of g.drawers ?? []) {
        expect(DRAWER_LABELS[d], `分组 ${g.id} 的抽屉 ${d} 没有名字`).toBeTruthy()
      }
    }
  })

  it('⭐⭐ 设置页承载了除设置页本身以外的全部视图', () => {
    expect([...settingsHostedViews()].sort()).toEqual(
      EXPECTED_VIEWS.filter((v) => v !== 'settings').sort(),
    )
  })

  it('⭐ 只有 chat 不在设置区域; 其余视图都从设置页进入', () => {
    expect(isSettingsArea('chat')).toBe(false)
    for (const v of EXPECTED_VIEWS) {
      if (v === 'chat') continue
      expect(isSettingsArea(v), `${v} 应当属于设置区域`).toBe(true)
    }
  })

  it('⭐ 每个 nav=canvas 的视图, 要么有左栏静态项, 要么在设置页/页签里有入口', () => {
    const railCovered = new Set<View>(RAIL_GROUPS.flatMap((g) => g.canvas ?? []))
    const settingsCovered = new Set<View>(settingsHostedViews())
    const tabCovered = new Set<View>(Object.values(CANVAS_TAB_VIEWS) as View[])
    for (const v of EXPECTED_VIEWS) {
      if (VIEWS[v].nav !== 'canvas') continue
      expect(
        railCovered.has(v) || tabCovered.has(v) || settingsCovered.has(v),
        `${v} 是画布型视图, 却没有任何入口 ⇒ 它进不去`,
      ).toBe(true)
    }
  })

  it('⭐ 页签深链表自洽: 承载它的画布是 rail 型, 被承载的是 canvas 型', () => {
    for (const [host, tab] of Object.entries(CANVAS_TAB_VIEWS)) {
      expect(VIEWS[host as View].nav, `承载页签的 ${host} 应当是左栏静态项 (rail)`).toBe('rail')
      expect(VIEWS[tab as View].nav, `被页签承载的 ${tab} 应当是画布型 (canvas)`).toBe('canvas')
      expect(VIEWS[tab as View].module, `${tab} 与承载它的 ${host} 不在同一模块`).toBe(
        VIEWS[host as View].module,
      )
    }
  })

  it('每个分组的 module 与分组内视图的 module 一致', () => {
    for (const g of RAIL_GROUPS) {
      for (const v of g.canvas ?? []) {
        expect(VIEWS[v].module, `分组 ${g.id} 里的 ${v} 归属另一个模块`).toBe(g.module)
      }
      if (g.list) {
        for (const v of LIST_VIEWS[g.list]) {
          expect(VIEWS[v].module, `列表 ${g.list} 里的 ${v} 归属另一个模块`).toBe(g.module)
        }
      }
    }
  })

  it('知识库左栏分组标题非空', () => {
    for (const g of railGroupsOf('knowledge')) expect(g.title, `分组 ${g.id} 缺标题`).toBeTruthy()
  })

  it('⭐⭐ 本体是**知识库模块**的 rail 型视图, 入口在设置页「知识与检索」组', () => {
    expect(VIEWS.ontology.nav).toBe('rail')
    expect(VIEWS.ontology.module).toBe('knowledge')
    const knowledgeGroup = SETTINGS_GROUPS.find((g) => g.id === 'knowledge')
    expect(knowledgeGroup?.views).toContain('ontology')
    expect(knowledgeGroup?.drawers).toContain('retrieval-config')
  })

  it('⭐ docs / graph 是**抽屉型**视图 —— 它们永远不成为画布', () => {
    expect(VIEWS.docs.nav).toBe('drawer')
    expect(VIEWS.graph.nav).toBe('drawer')
  })

  it('⭐ tasks / dashboard 是**深链**视图 —— 由编排页/观测页的页签承载', () => {
    expect(VIEWS.tasks.nav).toBe('canvas')
    expect(VIEWS.dashboard.nav).toBe('canvas')
    expect(VIEWS.tasks.module).toBe('workforce')
    expect(VIEWS.dashboard.module).toBe('workforce')
  })
})

describe('权限与标题', () => {
  it('⭐⭐ 管理页按**权限码**开, 不按角色名 (8-O 换了契约)', () => {
    const req = VIEWS.admin.requiresPermission
    expect(req, '管理视图必须有权限码门控(8-O 之前是 requiresRole)').toBeTruthy()

    // 持有该权限码 ⇒ 进得来
    expect(canSee('admin', [req!])).toBe(true)

    // ⭐ 角色名叫 admin 但**没有**权限码 ⇒ 后端是 403 ⇒ 界面也不该给入口
    expect(canSee('admin', ['admin'])).toBe(false)
    // 别的权限码同样不该放行
    expect(canSee('admin', ['task:read'])).toBe(false)
    expect(canSee('admin', undefined)).toBe(false)
  })

  it('非管理视图对任何已登录用户可见', () => {
    for (const v of EXPECTED_VIEWS) {
      if (v === 'admin') continue
      expect(canSee(v, ['task:read']), `${v} 不该对普通用户隐藏`).toBe(true)
    }
  })

  it('viewTitle 回落到 label', () => {
    // graph 没有显式 title → 回落到 label
    expect(viewTitle('graph')).toBe(VIEWS.graph.label)
    expect(viewTitle('chief')).toBe('主管 · 首页')
    expect(viewTitle('settings')).toBe('设置')
  })

  it('侧栏宽度是单一真相源', () => {
    expect(SIDER_WIDTH).toBeGreaterThan(SIDER_COLLAPSED)
    expect(SIDER_COLLAPSED).toBeGreaterThan(0)
    expect(SIDER_WIDTH).toBe(260)
  })
})
