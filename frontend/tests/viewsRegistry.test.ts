/**
 * ============================================================
 * views.ts 视图注册表 —— S5 单模块「运维工作台」守卫
 * ============================================================
 *
 * ⭐ 存在的理由: `View` 联合类型历史上曾在三处各声明一份, 漏改任何一处
 *   都不报错, 只会在运行时白屏或导航出现死条目。VIEWS 是单一真相源。
 *
 * ⭐⭐ 2026-12-16 S5 工业运维工作台 (单模块 IA):
 *   · 双模块（知识库 / 虚拟员工）收敛成唯一模块 `ops`（运维工作台）。
 *   · 旧视图 office / chief / workspace / employees / orchestration / dashboard
 *     随虚拟办公室、自定义工作流、组织级事实一起退役。
 *   · 左栏六组: 会话（列表）/ 运行 / 资产 / 知识（列表）/ 语义 / 系统 + 底部设置。
 *
 * ⭐⭐⭐ 本守卫断言的是"注册表与左栏分组表/设置页分组表一致" ——
 *   改了 VIEWS 却忘了改入口声明, 这里立刻红 (而不是留一个没有入口的死条目)。
 */

import { describe, it, expect } from 'vitest'
import {
  VIEWS,
  MODULES,
  RAIL_GROUPS,
  LIST_VIEWS,
  SETTINGS_VIEWS,
  SETTINGS_GROUPS,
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
  // 运行
  'chat',
  'tasks',
  'approvals',
  // 资产
  'devices',
  'docs',
  'graph',
  // 语义
  'ontology',
  'alignments',
  'mechanism',
  'draft-import',
  // 系统
  'observability',
  // 设置区
  'settings',
  'extensions',
  'admin',
]

const VALID_SLOTS: NavSlot[] = ['rail', 'drawer', 'settings']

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

describe('单模块归属 (ops 运维工作台)', () => {
  it('每个视图都声明了归属模块, 或明确是设置区 (module === null)', () => {
    for (const [key, def] of Object.entries(VIEWS)) {
      if (def.nav === 'settings') {
        expect(def.module, `${key} 是设置区 ⇒ 应为 null`).toBeNull()
      } else {
        expect(MODULE_IDS, `${key} 的 module 非法`).toContain(def.module)
      }
    }
  })

  it('模块只有一个: 运维工作台 (ops)', () => {
    expect(MODULE_IDS).toEqual(['ops'])
    expect(MODULES.map((m) => m.id)).toEqual(MODULE_IDS)
    expect(MODULES.map((m) => m.label)).toEqual(['运维工作台'])
  })

  it('⭐ 默认画布 chat 属于本模块', () => {
    expect(defaultViewOf('ops')).toBe('chat')
    for (const m of MODULE_IDS) {
      const v = defaultViewOf(m)
      expect(VIEWS[v].module, `${m} 的默认画布 ${v} 不属于本模块`).toBe(m)
    }
  })

  it('设置区视图 moduleOf 回落当前模块; 有归属的视图切到 ops', () => {
    expect(moduleOf('extensions', 'ops')).toBe('ops')
    expect(moduleOf('admin', 'ops')).toBe('ops')
    expect(moduleOf('settings', 'ops')).toBe('ops')
    expect(moduleOf('devices', 'ops')).toBe('ops')
    expect(moduleOf('chat', 'ops')).toBe('ops')
  })
})

describe('左栏分组表 (可达性契约)', () => {
  /** 可达集合 = 左栏静态项 + 动态列表 + 设置入口 + 设置页静态入口 */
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
    return reachable
  }

  it('⭐⭐ 14 个 view id 一个都可达 —— 左栏/设置/列表各入口并集', () => {
    const reachable = reachableViews()
    const missing = EXPECTED_VIEWS.filter((v) => !reachable.has(v))
    expect(missing, `这些视图没有任何入口 ⇒ 死条目: ${missing.join(', ')}`).toEqual([])
  })

  it('可达集合与注册表**完全一致**(不多不少)', () => {
    expect([...reachableViews()].sort()).toEqual([...EXPECTED_VIEWS].sort())
  })

  it('⭐ 旧 canvas 槽位已退役 —— 没有任何视图再用它 (否则入口会静默缺失)', () => {
    const stale = EXPECTED_VIEWS.filter((v) => (VIEWS[v].nav as string) === 'canvas')
    expect(stale, 'canvas 槽位已随 S5 单模块布局退役; 这些视图的入口不可达').toEqual([])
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

  it('⭐ 左栏六组: 会话(列表) / 运行 / 资产 / 知识(列表) / 语义 / 系统', () => {
    expect(railGroupsOf('ops').map((g) => g.id)).toEqual([
      'conversations',
      'run',
      'assets',
      'knowledge',
      'semantics',
      'system',
    ])
    const byId = Object.fromEntries(RAIL_GROUPS.map((g) => [g.id, g]))
    expect(byId.conversations.list).toBe('conversations')
    expect(byId.knowledge.list).toBe('documents')
    expect(byId.run.canvas).toEqual(['chat', 'tasks', 'approvals'])
    expect(byId.assets.canvas).toEqual(['devices'])
    expect(byId.semantics.canvas).toEqual(['ontology', 'alignments', 'mechanism', 'draft-import'])
    expect(byId.system.canvas).toEqual(['observability'])
  })

  it('⭐ chat 是默认主画布, 入口走会话列表 (nav=rail + list conversations)', () => {
    expect(defaultViewOf('ops')).toBe('chat')
    expect(VIEWS.chat.module).toBe('ops')
    expect(VIEWS.chat.nav).toBe('rail')
    expect(LIST_VIEWS.conversations).toContain('chat')
  })

  it('⭐ docs / graph 是**抽屉型**视图 —— 它们永远不成为画布', () => {
    expect(VIEWS.docs.nav).toBe('drawer')
    expect(VIEWS.graph.nav).toBe('drawer')
    expect(LIST_VIEWS.documents).toEqual(['docs', 'graph'])
  })
})

describe('设置页分组', () => {
  it('⭐ 设置区左栏入口只有「设置」; 1 个分组「系统与检索」', () => {
    expect(SETTINGS_VIEWS).toEqual(['settings'])
    expect(SETTINGS_GROUPS.map((g) => g.id)).toEqual(['system'])
    for (const g of SETTINGS_GROUPS) {
      expect(g.title, `分组 ${g.id} 缺标题`).toBeTruthy()
      expect(g.description, `分组 ${g.id} 缺说明`).toBeTruthy()
    }
  })

  it('⭐⭐ 设置页承载 拓展/管理 + 检索配置抽屉; 不重复放会话/资产/语义入口', () => {
    const hosted = new Set(settingsHostedViews())
    expect([...hosted].sort()).toEqual(['admin', 'extensions'])
    const g = SETTINGS_GROUPS[0]
    expect(g.views).toEqual(['extensions', 'admin'])
    expect(g.drawers).toEqual(['retrieval-config'])
    expect(hosted.has('chat')).toBe(false)
    expect(hosted.has('devices')).toBe(false)
    expect(hosted.has('ontology')).toBe(false)
  })

  it('⭐ isSettingsArea 只对 settings / extensions / admin 为真', () => {
    for (const v of ['settings', 'extensions', 'admin'] as View[]) {
      expect(isSettingsArea(v), `${v} 应属于设置区域`).toBe(true)
    }
    for (const v of [
      'chat',
      'tasks',
      'approvals',
      'devices',
      'docs',
      'graph',
      'ontology',
      'alignments',
      'mechanism',
      'draft-import',
      'observability',
    ] as View[]) {
      expect(isSettingsArea(v), `${v} 不该高亮设置入口`).toBe(false)
    }
  })

  it('⭐ 每个设置分组至少有一个入口 (空分组 = 噪音)', () => {
    for (const g of SETTINGS_GROUPS) {
      const count = (g.views?.length ?? 0) + (g.drawers?.length ?? 0) + (g.list ? 1 : 0)
      expect(count, `分组 ${g.id} 是空分组`).toBeGreaterThan(0)
    }
  })
})

describe('权限与标题', () => {
  it('⭐⭐ 管理页按**权限码**开, 不按角色名', () => {
    const req = VIEWS.admin.requiresPermission
    expect(req, '管理视图必须有权限码门控').toBeTruthy()
    expect(canSee('admin', [req!])).toBe(true)
    expect(canSee('admin', ['admin'])).toBe(false)
    expect(canSee('admin', ['task:read'])).toBe(false)
    expect(canSee('admin', undefined)).toBe(false)
  })

  it('⭐ 权限码门控与后端同口径', () => {
    expect(VIEWS.tasks.requiresPermission).toBe('task:read')
    expect(VIEWS.approvals.requiresPermission).toBe('action:approve')
    expect(VIEWS.devices.requiresPermission).toBe('equipment:read')
    expect(VIEWS.mechanism.requiresPermission).toBe('equipment:read')
    expect(VIEWS.ontology.requiresPermission).toBe('ontology:read')
    expect(VIEWS.alignments.requiresPermission).toBe('ontology:read')
    expect(VIEWS['draft-import'].requiresPermission).toBe('ontology:manage')
    expect(VIEWS.observability.requiresPermission).toBe('audit:read')
    for (const v of ['chat', 'docs', 'graph', 'settings', 'extensions'] as View[]) {
      expect(VIEWS[v].requiresPermission, `${v} 不该被权限隐藏`).toBeUndefined()
    }
  })

  it('无权限码时视图被隐藏; 有权限码时可见', () => {
    expect(canSee('devices', ['task:read'])).toBe(false)
    expect(canSee('devices', ['equipment:read'])).toBe(true)
    expect(canSee('chat', undefined)).toBe(true)
  })

  it('viewTitle 回落到 label', () => {
    expect(viewTitle('graph')).toBe(VIEWS.graph.label)
    expect(viewTitle('ontology')).toBe('本体契约 · 对象与约束')
    expect(viewTitle('devices')).toBe('设备台账')
  })

  it('侧栏宽度是单一真相源', () => {
    expect(SIDER_WIDTH).toBeGreaterThan(SIDER_COLLAPSED)
    expect(SIDER_COLLAPSED).toBeGreaterThan(0)
    expect(SIDER_WIDTH).toBe(260)
  })
})
