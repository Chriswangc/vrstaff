/**
 * ============================================================
 * drawerNaming.test.tsx — 同一目的地只有一个名字 (2026-11-19 批次 UX-v3 · PRD F-11)
 * ============================================================
 *
 * ⭐⭐ 守的是 PRD F-11-a: 「检索配置」这一目的地, 界面上**全局同名**
 *   (设置页入口 / 抽屉标题两处一致), 名字取自注册表**单一出处**。
 *
 * ⭐ 2026-12-15: 检索配置入口从对话工具条 + 左栏底部移进设置页
 *   (设置 → 知识与检索 → 检索配置)，名字仍只从 DRAWER_LABELS 读。
 *
 * ⭐⭐ 纪律: **文案只写一份** (views.ts::DRAWER_LABELS), 别的文件**只读不存**。
 *   ⇒ 本守卫同时守两件事:
 *     ① 两个界面上的名字**逐字相同**;
 *     ② 两个界面**都不许自己抄一份**字面量 (抄了就会漂)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import SettingsPage from '../src/components/SettingsPage'
import AppDrawer from '../src/components/AppDrawer'
import { useDrawerStore } from '../src/stores/drawer'
import { useAuthStore } from '../src/stores/auth'
import { useWorkforceStore } from '../src/stores/workforce'
import { useOfficeStore } from '../src/stores/office'
import { useNavigationStore } from '../src/stores/navigation'
import { DRAWER_LABELS } from '../src/views'

vi.mock('../src/api/documents', () => ({
  getDocuments: vi.fn(async () => ({ documents: [] })),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateDocumentPermissions: vi.fn(),
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

const SRC = join(__dirname, '..', 'src')

/** 界面各自的文件 —— 任何一个自己抄了字面量, 这里就会红。 */
const CONSUMERS: { file: string; label: string }[] = [
  { file: join(SRC, 'components', 'SettingsPage.tsx'), label: '设置页入口' },
  { file: join(SRC, 'components', 'AppDrawer.tsx'), label: '抽屉标题' },
]

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'], permissions: [] } as any })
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
    const kinds: (keyof typeof DRAWER_LABELS)[] = [
      'document',
      'graph',
      'retrieval-config',
      'notification',
      'employee',
      'ontology-detail',
    ]
    for (const kind of kinds) {
      expect(DRAWER_LABELS[kind], `${kind} 没有名字`).toBeTruthy()
    }
  })

  it('⭐⭐⭐ 两个界面**都不许自己抄一份**字面量 (抄了就会漂)', () => {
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

  it('⭐⭐⭐ 设置页入口的名字 = 注册表里的名字', () => {
    render(
      <AntApp>
        <SettingsPage activeEmployeeId={null} onNavigate={() => {}} onOpenEmployee={() => {}} />
      </AntApp>,
    )
    const item = screen.getByTestId('settings-entry-drawer-retrieval-config')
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

  it('⭐⭐ 点设置页入口 ⇒ 开的正是这个目的地', () => {
    render(
      <AntApp>
        <SettingsPage activeEmployeeId={null} onNavigate={() => {}} onOpenEmployee={() => {}} />
      </AntApp>,
    )
    screen.getByTestId('settings-entry-drawer-retrieval-config').click()
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })
})
