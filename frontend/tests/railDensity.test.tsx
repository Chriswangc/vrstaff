/**
 * ============================================================
 * railDensity.test.tsx — 左栏「去冗余 + 密度」守卫
 * ============================================================
 *
 * 对应实现:
 *   shell/ModuleRail.tsx / shell/RailGroup.tsx / views.ts / styles/shell.css
 *
 * ⭐ 本文件守的是 2026-11-19 批次 UX-v2 的两条:
 *
 *   1. ⭐⭐ **组标题不得与组内条目同名** (F-03 / 设计 P0-1 / P0-2):
 *      此前 `ModuleRail.tsx` 渲染静态条目时用的是 `label={g.title}` ——
 *      于是「编排」组标题下面压着一个也叫「编排」的条目, 「审批」「观测」
 *      同款 ⇒ 左栏出现三条**重复**词 + 三条文字左缘(18/38/46px)。
 *      ⇒ 现在: 条目文案取**注册表** `VIEWS[v].label`、条目**必带图标**,
 *        **单条目组不再渲染组标题**(带动态列表的组仍然保留标题 ——
 *        那是"分组", 不是一条入口)。
 *
 *   2. ⭐⭐ 知识库模块有**常驻静态入口**指向主画布 (F-04 / 设计 IA-4):
 *      此前「对话检索」只能从**会话列表里的某一条**进 ⇒ 会话列表为空时,
 *      左栏里**没有任何东西**指向当前画布(用户不知道自己在对话页)。
 *
 * ⚠️ 断言落在**渲染结果**上(不扫源码): 扫源码只能证明"某行字面量还在",
 *   证明不了"界面上真的是这样"。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import ModuleRail from '../src/shell/ModuleRail'
import { useWorkforceStore } from '../src/stores/workforce'
import { useAuthStore } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'
import { VIEWS } from '../src/views'
import type { Module, View } from '../src/views'

function renderRail(over: Partial<React.ComponentProps<typeof ModuleRail>> = {}) {
  const props: React.ComponentProps<typeof ModuleRail> = {
    module: 'knowledge',
    view: 'chat',
    activeEmployeeId: null,
    collapsed: false,
    onCollapsedChange: () => {},
    onModuleChange: () => {},
    onNavigate: () => {},
    onOpenEmployee: () => {},
    ...over,
  }
  return render(<ModuleRail {...props} />)
}

beforeEach(() => {
  useWorkforceStore.setState({ employees: [] })
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
})

// ------------------------------------------------------------
// 一、条目文案与图标 (设计 P0-1)
// ------------------------------------------------------------

describe('左栏条目 · 文案取注册表 + 必带图标', () => {
  it('⭐ 条目文案取 VIEWS[v].label, 不再取组标题', () => {
    renderRail({ module: 'workforce', view: 'orchestration' })
    const item = screen.getByTestId('rail-view-orchestration')
    expect(item.textContent ?? '').toContain(VIEWS.orchestration.label)
  })

  it('⭐⭐ 每个静态条目都**有图标** (左栏的文字左缘因此能收敛成一条轴)', () => {
    renderRail({ module: 'workforce', view: 'orchestration' })
    for (const v of ['orchestration', 'approvals', 'observability'] as View[]) {
      const item = screen.getByTestId(`rail-view-${v}`)
      expect(
        item.querySelector('.anticon'),
        `${v} 条目没有图标 ⇒ 左栏出现"只有文字"的条目, 文字左缘会多出第四条轴`,
      ).toBeTruthy()
    }
  })

  it('⭐⭐ 组标题与条目文案**不再同名** (编排组里没有一条叫「编排」)', () => {
    renderRail({ module: 'workforce', view: 'orchestration' })
    // 静态条目按注册表文案渲染
    expect(screen.getByTestId('rail-view-orchestration').textContent).toContain(
      VIEWS.orchestration.label,
    )
    // ⭐ 而组标题**根本不存在**(单条目组不渲染标题) ⇒ 不存在同名父子
    expect(screen.queryByTestId('rail-group-title-编排')).toBeNull()
  })
})

// ------------------------------------------------------------
// 二、单条目组不渲染组标题 (设计 P0-2)
// ------------------------------------------------------------

describe('左栏分组 · 单条目组不出标题', () => {
  it('⭐⭐ 编排 / 审批 / 观测 三组的标题退场, 但**分组本身仍在**', () => {
    renderRail({ module: 'workforce' })
    for (const t of ['编排', '审批', '观测']) {
      expect(screen.queryByTestId(`rail-group-title-${t}`), `${t} 组不该再出标题`).toBeNull()
      expect(screen.getByTestId(`rail-group-${t}`), `${t} 分组本身应当仍在`).toBeTruthy()
    }
  })

  it('⭐ 带动态列表的组**仍然保留标题** (那是"分组", 不是一条入口)', () => {
    const { unmount } = renderRail({ module: 'workforce' })
    expect(screen.getByTestId('rail-group-title-工位')).toBeTruthy()
    unmount()

    renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('rail-group-title-会话')).toBeTruthy()
    expect(screen.getByTestId('rail-group-title-文档')).toBeTruthy()
  })
})

// ------------------------------------------------------------
// 三、知识库常驻静态入口 (F-04 / IA-4)
// ------------------------------------------------------------

describe('知识库 · 常驻静态入口', () => {
  it('⭐⭐ 左栏有一个指向主画布「对话检索」的**静态条目**', () => {
    renderRail({ module: 'knowledge', view: 'chat' })
    const item = screen.getByTestId('rail-view-chat')
    expect(item.textContent ?? '').toContain(VIEWS.chat.label)
    expect(item.querySelector('.anticon'), '静态入口必须带图标').toBeTruthy()
  })

  it('⭐⭐ 点它 → onNavigate 收到 chat (它真的能进主画布)', () => {
    const seen: View[] = []
    renderRail({ module: 'knowledge', view: 'chat', onNavigate: (v) => seen.push(v) })
    screen.getByTestId('rail-view-chat').click()
    expect(seen).toEqual(['chat'])
  })

  it('⭐ 知识库模块仍然有「会话」「文档」两组 (可达性四路并集不减少)', () => {
    renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('rail-group-会话')).toBeTruthy()
    expect(screen.getByTestId('rail-group-文档')).toBeTruthy()
  })
})

// ------------------------------------------------------------
// 四、窄屏覆盖层 (F-01)
// ------------------------------------------------------------

describe('窄屏 · 左栏改成覆盖层', () => {
  it('⭐⭐ overlay ⇒ 左栏挂上覆盖层类 (形态由 CSS 摆成 fixed)', () => {
    renderRail({ module: 'knowledge', overlay: true })
    const rail = screen.getByTestId('module-rail')
    expect(rail.className).toContain('module-rail-overlay')
  })

  it('⭐ 宽屏(overlay=false) ⇒ 左栏**不是**覆盖层', () => {
    renderRail({ module: 'knowledge' })
    expect(screen.getByTestId('module-rail').className).not.toContain('module-rail-overlay')
  })

  it('⭐⭐ 覆盖层展开 ⇒ 出遮罩; 点遮罩 ⇒ 收起', () => {
    const closed: number[] = []
    renderRail({
      module: 'knowledge',
      overlay: true,
      overlayOpen: true,
      onOverlayClose: () => closed.push(1),
    })
    expect(screen.getByTestId('module-rail').className).toContain('module-rail-overlay-open')
    const scrim = screen.getByTestId('module-rail-scrim')
    expect(scrim).toBeTruthy()
    scrim.click()
    expect(closed.length, '点遮罩没有收起覆盖层').toBe(1)
  })

  it('⭐ 覆盖层收起时**不出遮罩** (否则画布一直被盖着)', () => {
    renderRail({ module: 'knowledge', overlay: true, overlayOpen: false })
    expect(screen.queryByTestId('module-rail-scrim')).toBeNull()
  })

  it('⭐⭐ 覆盖层形态下**忽略折叠态** (它是按需唤出的, 再折叠一次没意义)', () => {
    // 折叠态 ⇒ 64px 图标条, 列表装不下; 覆盖层必须是 260px 展开态
    renderRail({ module: 'knowledge', collapsed: true, overlay: true })
    const rail = screen.getByTestId('module-rail')
    expect(rail.className).not.toContain('ant-layout-sider-collapsed')
  })
})
