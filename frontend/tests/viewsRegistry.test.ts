/**
 * ============================================================
 * views.ts 视图注册表 —— 双模块 IA + 知识库模式收敛守卫
 * ============================================================
 *
 * ⭐ 存在的理由: `View` 联合类型历史上曾在三处各声明一份, 漏改任何一处
 *   都不报错, 只会在运行时白屏或导航出现死条目。VIEWS 是单一真相源,
 *   这条测试守住它。
 *
 * ⭐⭐ 2026-12-15 布局调整:
 *   · 「知识库」与「虚拟员工」仍是**并列的两个大模块**, 顶部模块切换器
 *     可在两者之间切换 (模块各记各的最后画布)。
 *   · 知识库模式默认主画布是知识问答(chat)；左栏只剩「会话（对话管理）」
 *     + 底部设置 —— 不再出现「标准 RAG 知识库」导航项/标签。
 *     知识库侧其余入口收进设置页 (SETTINGS_GROUPS, 3 组可折叠)。
 *   · 虚拟员工模块保留自己的左栏分组 (工位 / 编排 / 审批 / 观测),
 *     不塞进设置页。
 *
 * ⭐⭐⭐ 本守卫必须能**自己红** —— 它断言的是"注册表与左栏分组表/设置页分组表
 *   一致", 不是"页面上长什么样"。如果有人改了 VIEWS 却忘了改入口声明,
 *   这里会立刻红 (而不是让某个 view 变成没有入口的死条目)。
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
import type { View, NavSlot } from '../src/views'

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
  // 设置区 (知识库模式其余入口 + 两模块共享系统入口)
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

  it('模块只有两个: 知识库 / 虚拟员工 (并列可切换)', () => {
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

  it('设置/设置区视图不强制切模块 (moduleOf 对 null 归属回落当前模块)', () => {
    expect(moduleOf('extensions', 'knowledge')).toBe('knowledge')
    expect(moduleOf('admin', 'workforce')).toBe('workforce')
    expect(moduleOf('settings', 'workforce')).toBe('workforce')
    // 有明确归属的视图会切模块
    expect(moduleOf('office', 'knowledge')).toBe('workforce')
    expect(moduleOf('chat', 'workforce')).toBe('knowledge')
  })
})

describe('左栏分组表 (可达性契约)', () => {
  /**
   * ⭐ 可达集合 = 入口并集:
   *   ① 左栏静态项 (RAIL_GROUPS[].canvas)
   *   ② 左栏/设置页动态列表项 (LIST_VIEWS) —— 会话 / 文档 / 名册
   *   ③ 左栏底部设置入口 (SETTINGS_VIEWS)
   *   ④ 设置页静态视图入口 (SETTINGS_GROUPS[].views)
   *   ⑤ **画布内页签** (CANVAS_TAB_VIEWS) —— 深链视图 tasks / dashboard
   */
  function reachableViews(): Set<View> {
    const reachable = new Set<View>()
    for (const g of RAIL_GROUPS) {
      for (const v of g.canvas ?? []) reachable.add(v)
      if (g.list) for (const v of LIST_VIEWS[g.list]) reachable.add(v)
    }
    for (const v of SETTINGS_VIEWS) reachable.add(v)
    for (const g of SETTINGS_GROUPS) {
      for (const v of g.views ?? []) reachable.add(v)
      if (g.list) for (const v of LIST_VIEWS[g.list]) reachable.add(v)
    }
    for (const v of Object.values(CANVAS_TAB_VIEWS)) reachable.add(v)
    return reachable
  }

  it('⭐⭐ 16 个 view id 一个都可达 —— 左栏/设置/页签各入口并集', () => {
    const reachable = reachableViews()
    const missing = EXPECTED_VIEWS.filter((v) => !reachable.has(v))
    expect(missing, `这些视图没有任何入口 ⇒ 死条目: ${missing.join(', ')}`).toEqual([])
  })

  it('可达集合与注册表**完全一致**(不多不少 —— 多了说明表里有幽灵视图)', () => {
    expect([...reachableViews()].sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('⭐ 每个 nav=canvas 的视图, 要么有动态列表项, 要么在设置页/左栏/页签有入口', () => {
    const railCovered = new Set<View>(RAIL_GROUPS.flatMap((g) => g.canvas ?? []))
    const listCovered = new Set<View>(Object.values(LIST_VIEWS).flat() as View[])
    const settingsCovered = new Set<View>(settingsHostedViews())
    const tabCovered = new Set<View>(Object.values(CANVAS_TAB_VIEWS) as View[])
    for (const v of EXPECTED_VIEWS) {
      if (VIEWS[v].nav !== 'canvas') continue
      expect(
        railCovered.has(v) || listCovered.has(v) || settingsCovered.has(v) || tabCovered.has(v),
        `${v} 是画布型视图, 却没有左栏/设置/列表/页签入口 ⇒ 它进不去`,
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

  it('每个左栏分组的 module 与分组内视图的 module 一致', () => {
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

  it('每个模块至少有一组, 且分组标题非空', () => {
    for (const m of MODULE_IDS) {
      const groups = railGroupsOf(m)
      expect(groups.length, `${m} 没有任何分组`).toBeGreaterThan(0)
      for (const g of groups) expect(g.title, `分组 ${g.id} 缺标题`).toBeTruthy()
    }
  })

  it('⭐ 知识库左栏只有会话（对话管理）列表分组; 虚拟员工保留工位/编排/审批/观测', () => {
    const knowledge = railGroupsOf('knowledge')
    expect(knowledge.map((g) => g.id)).toEqual(['conversations'])
    expect(knowledge[0].list).toBe('conversations')
    expect(knowledge[0].canvas, '知识库左栏没有静态画布导航项(不出现「标准 RAG 知识库」)').toBeUndefined()

    expect(railGroupsOf('workforce').map((g) => g.id)).toEqual([
      'stations',
      'orchestration',
      'approvals',
      'observability',
    ])
  })

  it('⭐ chat 仍是知识库默认主画布, 但没有左栏静态条目 (入口走会话列表)', () => {
    expect(defaultViewOf('knowledge')).toBe('chat')
    expect(VIEWS.chat.module).toBe('knowledge')
    expect(LIST_VIEWS.conversations).toContain('chat')
  })

  it('⭐ 本体是知识库模块的 rail 型视图, 入口在设置页「知识与检索」组', () => {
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

describe('设置页分组 (知识库侧入口)', () => {
  it('⭐ 设置区左栏入口只有「设置」; 3 个分组按声明顺序 (会话已回到左栏)', () => {
    expect(SETTINGS_VIEWS).toEqual(['settings'])
    expect(SETTINGS_GROUPS.map((g) => g.id)).toEqual([
      'documents',
      'knowledge',
      'system',
    ])
    for (const g of SETTINGS_GROUPS) {
      expect(g.title, `分组 ${g.id} 缺标题`).toBeTruthy()
      expect(g.description, `分组 ${g.id} 缺说明`).toBeTruthy()
    }
  })

  it('⭐⭐ 设置页**不承载虚拟员工模块** —— 它是并列模块, 有自己的左栏导航', () => {
    const hosted = new Set(settingsHostedViews())
    for (const v of ['office', 'chief', 'workspace', 'employees', 'orchestration', 'approvals', 'observability'] as View[]) {
      expect(hosted.has(v), `虚拟员工视图 ${v} 不该出现在设置页承载列表里`).toBe(false)
    }
    for (const g of SETTINGS_GROUPS) {
      expect(g.list, `设置页不该承载 stations 列表`).not.toBe('stations')
      for (const v of g.views ?? []) {
        expect(VIEWS[v].module, `设置页入口 ${v} 不该属于虚拟员工模块`).not.toBe('workforce')
      }
    }
    expect(SETTINGS_GROUPS.some((g) => g.id === 'workforce')).toBe(false)
  })

  it('⭐⭐ 设置页承载知识库侧动态列表与静态入口 (文档/图谱/本体/拓展/管理)', () => {
    const hosted = new Set(settingsHostedViews())
    for (const v of ['docs', 'graph', 'ontology', 'extensions', 'admin'] as View[]) {
      expect(hosted.has(v), `设置页承载列表缺 ${v}`).toBe(true)
    }
    // 会话（对话管理）住在左栏「会话」分组 ⇒ 不在设置页承载列表里
    expect(hosted.has('chat')).toBe(false)
    // 页签深链视图不归设置页
    expect(hosted.has('tasks')).toBe(false)
    expect(hosted.has('dashboard')).toBe(false)
  })

  it('⭐ 设置区高亮 (isSettingsArea): 知识库侧非 chat 页面为真; 虚拟员工模块为假', () => {
    expect(isSettingsArea('chat')).toBe(false)
    for (const v of ['settings', 'ontology', 'docs', 'graph', 'extensions', 'admin'] as View[]) {
      expect(isSettingsArea(v), `${v} 应属于设置区域`).toBe(true)
    }
    for (const v of [
      'office',
      'chief',
      'workspace',
      'employees',
      'orchestration',
      'approvals',
      'observability',
      'tasks',
      'dashboard',
    ] as View[]) {
      expect(isSettingsArea(v), `${v} 是虚拟员工模块页面, 不该高亮设置入口`).toBe(false)
    }
  })

  it('⭐ 每个设置分组至少有一个入口 (空分组 = 噪音)', () => {
    for (const g of SETTINGS_GROUPS) {
      const count =
        (g.views?.length ?? 0) + (g.drawers?.length ?? 0) + (g.list ? 1 : 0)
      expect(count, `分组 ${g.id} 是空分组`).toBeGreaterThan(0)
    }
  })
})

describe('权限与标题', () => {
  it('⭐⭐ 管理页按**权限码**开, 不按角色名 (8-O 换了契约)', () => {
    const req = VIEWS.admin.requiresPermission
    expect(req, '管理视图必须有权限码门控(8-O 之前是 requiresRole)').toBeTruthy()
    expect(canSee('admin', [req!])).toBe(true)
    expect(canSee('admin', ['admin'])).toBe(false)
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
    expect(viewTitle('graph')).toBe(VIEWS.graph.label)
    expect(viewTitle('chief')).toBe('主管 · 首页')
  })

  it('侧栏宽度是单一真相源', () => {
    expect(SIDER_WIDTH).toBeGreaterThan(SIDER_COLLAPSED)
    expect(SIDER_COLLAPSED).toBeGreaterThan(0)
    expect(SIDER_WIDTH).toBe(260)
  })
})
