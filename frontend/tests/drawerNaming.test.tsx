/**
 * ============================================================
 * drawerNaming.test.tsx — 同一目的地只有一个名字 (2026-11-19 批次 UX-v3 · PRD F-11)
 * ============================================================
 *
 * ⭐⭐ 守的是 PRD F-11-a: 「检索配置」这一目的地, 界面上**全局同名**
 *   (左栏 / 对话工具条 / 抽屉标题三处一致), 名字取自注册表**单一出处**。
 *
 * 缺陷 (PRD F-11 证据): 同一个抽屉有三个名字 ——
 *   左栏底部「全局配置」/ 对话工具条「检索配置」/ 抽屉标题「全局配置」
 *   ⇒ 用户以为是三样东西。
 *
 * ⭐⭐ 纪律: **文案只写一份** (views.ts::DRAWER_LABELS), 别的文件**只读不存**。
 *   ⇒ 本守卫同时守两件事:
 *     ① 三个界面上的名字**逐字相同**;
 *     ② 三个界面**都不许自己抄一份**字面量 (抄了就会漂)。
 *
 * ⭐⭐ 本守卫必须能**自己红**: 它断言的是"名字只有一处出处"。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen, waitFor } from '@testing-library/react'
import ModuleRail from '../src/shell/ModuleRail'
import AppDrawer from '../src/components/AppDrawer'
import { useDrawerStore } from '../src/stores/drawer'
import { useAuthStore } from '../src/stores/auth'
import { useWorkforceStore } from '../src/stores/workforce'
import { useOfficeStore } from '../src/stores/office'
import { useNavigationStore } from '../src/stores/navigation'
import { DRAWER_LABELS } from '../src/views'

const SRC = join(__dirname, '..', 'src')

/** 三个界面各自的文件 —— 任何一个自己抄了字面量, 这里就会红。 */
const CONSUMERS: { file: string; label: string }[] = [
  { file: join(SRC, 'shell', 'ModuleRail.tsx'), label: '左栏底部设置区' },
  { file: join(SRC, 'components', 'pages', 'ChatRetrievalPage.tsx'), label: '对话画布工具条' },
  { file: join(SRC, 'components', 'AppDrawer.tsx'), label: '抽屉标题' },
]

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
  useWorkforceStore.setState({ employees: [] })
  useOfficeStore.setState({
    employees: [],
    detail: null,
    loadingDetail: false,
    detailError: null,
    selectedEmployeeId: null,
  })
  useNavigationStore.setState({ pendingView: null, pendingEmployeeId: null })
})

describe('抽屉目的地的名字只有一个出处 (PRD F-11)', () => {
  it('⭐⭐⭐ 注册表里有这个目的地的名字', () => {
    expect(DRAWER_LABELS['retrieval-config']).toBeTruthy()
    // 6 种抽屉 kind 都有名字 (抽屉家族不允许有"没名字"的那一种)
    // ⭐⭐ 2026-12-10 本体模块: 新增第 6 种 `ontology-detail` ⇒ 同步登记。
    for (const kind of [
      'document',
      'graph',
      'retrieval-config',
      'notification',
      'employee',
      'ontology-detail',
    ]) {
      expect(DRAWER_LABELS[kind], `${kind} 没有名字`).toBeTruthy()
    }
  })

  it('⭐⭐⭐ 三个界面**都不许自己抄一份**字面量 (抄了就会漂)', () => {
    for (const c of CONSUMERS) {
      const src = readFileSync(c.file, 'utf-8')
      expect(
        src,
        `${c.label} (${c.file}) 没有引用 DRAWER_LABELS ⇒ 名字各写各的, 迟早漂`,
      ).toContain('DRAWER_LABELS')
      // 不许出现旧的两个名字的字面量
      expect(
        src,
        `${c.label} 里还写着「全局配置」/「检索配置」字面量 ⇒ 名字有第二份出处`,
      ).not.toMatch(/['"]全局配置['"]|['"]检索配置['"]/)
    }
  })

  it('⭐⭐⭐ 左栏底部设置区的名字 = 注册表里的名字', () => {
    render(
      <ModuleRail
        module="knowledge"
        view="chat"
        activeEmployeeId={null}
        collapsed={false}
        onCollapsedChange={() => {}}
        onModuleChange={() => {}}
        onNavigate={() => {}}
        onOpenEmployee={() => {}}
      />,
    )
    const item = screen.getByTestId('rail-settings-config')
    expect(item.textContent?.trim()).toBe(DRAWER_LABELS['retrieval-config'])
  })

  it('⭐⭐⭐ 抽屉标题 = 注册表里的名字 (同一个目的地, 同一个名字)', async () => {
    useDrawerStore.setState({ kind: 'retrieval-config', payload: {} })
    render(<AppDrawer />)
    await waitFor(() => {
      const title = document.querySelector('.ant-drawer-title')
      expect(title, '抽屉标题没渲染出来').toBeTruthy()
      expect(title?.textContent?.trim()).toBe(DRAWER_LABELS['retrieval-config'])
    })
  })

  it('⭐⭐ 点左栏入口 ⇒ 开的正是这个目的地', () => {
    render(
      <ModuleRail
        module="knowledge"
        view="chat"
        activeEmployeeId={null}
        collapsed={false}
        onCollapsedChange={() => {}}
        onModuleChange={() => {}}
        onNavigate={() => {}}
        onOpenEmployee={() => {}}
      />,
    )
    screen.getByTestId('rail-settings-config').click()
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })
})
