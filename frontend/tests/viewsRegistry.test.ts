/**
 * ============================================================
 * views.ts 视图注册表 —— 双模块 IA 守卫 (2026-10-29)
 * ============================================================
 *
 * ⭐ 存在的理由: `View` 联合类型历史上曾在三处各声明一份, 漏改任何一处
 *   都不报错, 只会在运行时白屏或导航出现死条目。VIEWS 是单一真相源,
 *   这条测试守住它。
 *
 * ⭐⭐ 2026-10-29 双模块 IA 重塑 (specs/ia-restyle-spec.md):
 *   槽位语义从「primary/secondary/station/programmatic」(顶栏三分组)
 *   改成「rail/canvas/drawer/settings」(左栏分组 + 画布 + 抽屉 + 设置区),
 *   并新增 `module` 字段回答"它属于知识库还是虚拟员工"。
 *
 * ⭐⭐⭐ 本守卫必须能**自己红** —— 它断言的是"注册表与左栏分组表一致",
 *   不是"页面上长什么样"。如果有人改了 VIEWS 却忘了改 RAIL_GROUPS,
 *   这里会立刻红 (而不是让某个 view 变成没有入口的死条目)。
 */

import { describe, it, expect } from 'vitest'
import {
  VIEWS,
  MODULES,
  RAIL_GROUPS,
  LIST_VIEWS,
  SETTINGS_VIEWS,
  CANVAS_TAB_VIEWS,
  MODULE_IDS,
  viewTitle,
  canSee,
  moduleOf,
  railGroupsOf,
  defaultViewOf,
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
  // 设置区 (两模块共享)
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
    expect(moduleOf('extensions', 'knowledge')).toBe('knowledge')
    expect(moduleOf('admin', 'workforce')).toBe('workforce')
    // 有明确归属的视图会切模块
    expect(moduleOf('office', 'knowledge')).toBe('workforce')
    expect(moduleOf('chat', 'workforce')).toBe('knowledge')
  })
})

describe('左栏分组表 (可达性契约)', () => {
  /**
   * ⭐ 可达集合 = 四种入口的并集:
   *   ① 左栏静态项 (RAIL_GROUPS[].canvas)
   *   ② 左栏动态列表项 (LIST_VIEWS) —— 会话 / 文档 / 名册
   *   ③ 左栏底部设置区 (SETTINGS_VIEWS)
   *   ④ **画布内页签** (CANVAS_TAB_VIEWS) —— 深链视图 tasks / dashboard
   *
   * ⭐⭐ 口径说明 (别把它当成"所有视图都该是左栏条目"):
   *   ④ 这一类的入口**长得不一样** —— 它不是左栏条目, 是编排页/观测页的页签。
   *   早期版本漏了它, 于是可达性契约报"tasks / dashboard 是死条目" ——
   *   那不是死条目, 是契约口径没覆盖页签这一路入口。
   */
  function reachableViews(): Set<View> {
    const reachable = new Set<View>()
    for (const g of RAIL_GROUPS) {
      for (const v of g.canvas ?? []) reachable.add(v)
      if (g.list) for (const v of LIST_VIEWS[g.list]) reachable.add(v)
    }
    for (const v of SETTINGS_VIEWS) reachable.add(v)
    for (const v of Object.values(CANVAS_TAB_VIEWS)) reachable.add(v)
    return reachable
  }

  it('⭐⭐ 15 个 view id 一个都可达 —— 左栏静态项 + 动态列表 + 设置区 + 页签深链', () => {
    const reachable = reachableViews()
    const missing = EXPECTED_VIEWS.filter((v) => !reachable.has(v))
    expect(missing, `这些视图没有任何入口 ⇒ 死条目: ${missing.join(', ')}`).toEqual([])
  })

  it('可达集合与注册表**完全一致**(不多不少 —— 多了说明表里有幽灵视图)', () => {
    expect([...reachableViews()].sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('⭐ 每个 nav=canvas 的视图, 要么有左栏动态列表项, 要么由某个画布的页签承载', () => {
    const listCovered = new Set<View>(
      Object.values(LIST_VIEWS).flat() as View[],
    )
    const tabCovered = new Set<View>(Object.values(CANVAS_TAB_VIEWS) as View[])
    for (const v of EXPECTED_VIEWS) {
      if (VIEWS[v].nav !== 'canvas') continue
      expect(
        listCovered.has(v) || tabCovered.has(v),
        `${v} 是画布型视图, 却没有动态列表项也没有页签承载 ⇒ 它进不去`,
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

  it('每个模块至少有一组, 且分组标题非空', () => {
    for (const m of MODULE_IDS) {
      const groups = railGroupsOf(m)
      expect(groups.length, `${m} 没有任何分组`).toBeGreaterThan(0)
      for (const g of groups) expect(g.title, `分组 ${g.id} 缺标题`).toBeTruthy()
    }
  })

  it('知识库 = 对话检索 + 会话 + 文档; 虚拟员工 = 工位 + 编排 + 审批 + 观测', () => {
    // ⭐ 2026-11-19 批次 UX-v2 (设计 IA-4, 评审 §2.1 已批准):
    //   知识库模块新增**常驻静态入口组** `knowledge-home` (canvas: ['chat'])
    //   ⇒ 「对话检索」不再只能从会话列表里点进去 (会话列表为空时左栏就没
    //   任何东西指向当前画布)。
    //   ⚠️ 这条断言是**评审明确授权**同步改的 (review-vrstaff-v2 §2.1
    //      「需同步改 viewsRegistry.test.ts:197-205 一处断言」);
    //      可达性契约本身不破 (chat 被静态项与动态列表各算一次)。
    expect(railGroupsOf('knowledge').map((g) => g.id)).toEqual([
      'knowledge-home',
      'conversations',
      'documents',
    ])
    expect(railGroupsOf('workforce').map((g) => g.id)).toEqual([
      'stations',
      'orchestration',
      'approvals',
      'observability',
    ])
  })

  it('⭐⭐ 知识库有**常驻静态入口**指向主画布「对话检索」(IA-4)', () => {
    // ⚠️ 这条守的是"会话列表为空时, 左栏仍然有一个东西指向当前画布"。
    // ⭐⭐ 2026-12-10 本体模块: 这一组**多了一条**「本体」入口 ——
    //   本体进**已有的** knowledge-home 组 (左栏只减不增, 不新开一组),
    //   所以可达性契约不破 (本体多一个入口, 不是少一个)。
    const home = railGroupsOf('knowledge').find((g) => g.id === 'knowledge-home')
    expect(home, '知识库模块缺少常驻静态入口组 knowledge-home').toBeTruthy()
    expect(home!.canvas).toEqual(['chat', 'ontology'])
    // 它必须是**静态**入口 (不是又一份动态列表)
    expect(home!.list, 'knowledge-home 是静态入口组, 不该带动态列表').toBeUndefined()
  })

  it('⭐⭐ 本体是**知识库模块**的 rail 型视图 (不新开左栏分组)', () => {
    expect(VIEWS.ontology.nav).toBe('rail')
    expect(VIEWS.ontology.module).toBe('knowledge')
    // ⭐ 它住在**已有的** knowledge-home 组里 ⇒ 左栏不新增分组线
    expect(railGroupsOf('knowledge').map((g) => g.id)).toEqual([
      'knowledge-home',
      'conversations',
      'documents',
    ])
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
    // ⭐ 8-O: 能力判断改成按**权限码**(与后端 require_permission 同口径)。
    //   角色名**不是**判据 —— 自定义角色的 roles 里是 role_<hex12>,
    //   按角色名判时一个能力都判不出来, 而后端是放行的。
    // ⇒ 守卫钉的是**新契约**: 门控码取自注册表本身, 不写死字符串。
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
  })

  it('侧栏宽度是单一真相源', () => {
    expect(SIDER_WIDTH).toBeGreaterThan(SIDER_COLLAPSED)
    expect(SIDER_COLLAPSED).toBeGreaterThan(0)
    expect(SIDER_WIDTH).toBe(260)
  })
})
