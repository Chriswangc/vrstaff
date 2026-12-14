/**
 * ============================================================
 * settingsPage.test.tsx — 设置页 (知识库模式其余入口) 守卫
 * ============================================================
 *
 * 守的性质 (2026-12-15 布局调整):
 *   1. 知识库侧其余功能入口都按 SETTINGS_GROUPS 分组住在设置页里 (3 组);
 *   2. 分组可折叠/展开 (aria-expanded + 内容真消失/回来);
 *   3. 点页面入口 → onNavigate 收到原 view id;
 *   4. 动态列表 (文档) 仍由原组件承载 —— 不复制第二份;
 *   5. 管理入口按 role:manage 权限码过滤;
 *   6. 虚拟员工是**并列模块**、有自己左栏导航 ⇒ 不在设置页里
 *      (设置页不渲染工位/编排/审批/观测入口);
 *   7. 会话（对话管理）回到左栏「会话」分组 ⇒ 设置页**不再重复**出现会话入口。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { App as AntApp } from 'antd'
import SettingsPage from '../src/components/SettingsPage'
import { useAuthStore } from '../src/stores/auth'
import { useWorkforceStore } from '../src/stores/workforce'
import { useDocumentsStore } from '../src/stores/documents'
import { useDrawerStore } from '../src/stores/drawer'
import { SETTINGS_GROUPS } from '../src/views'
import type { View } from '../src/views'

vi.mock('../src/api/documents', () => ({
  getDocuments: vi.fn(async () => ({ documents: [] })),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateDocumentPermissions: vi.fn(),
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

beforeEach(() => {
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'], permissions: [] } as any })
  useWorkforceStore.setState({ employees: [] })
  useDocumentsStore.setState({ documents: [], loading: false, error: null })
  useDrawerStore.setState({ kind: null, payload: {} })
})

function renderSettings(over: Partial<React.ComponentProps<typeof SettingsPage>> = {}) {
  return render(
    <AntApp>
      <SettingsPage onNavigate={() => {}} {...over} />
    </AntApp>,
  )
}

describe('SettingsPage · 分组与入口', () => {
  it('⭐⭐ 设置页包含全部声明的分组 (3 组: 文档与图谱 / 知识与检索 / 系统; 不含虚拟员工与会话)', () => {
    renderSettings()
    for (const g of SETTINGS_GROUPS) {
      expect(screen.getByTestId(`settings-group-${g.id}`), `缺分组 ${g.id}`).toBeTruthy()
      expect(screen.getByTestId(`settings-group-toggle-${g.id}`)).toBeTruthy()
    }
    expect(SETTINGS_GROUPS.map((g) => g.id)).toEqual([
      'documents',
      'knowledge',
      'system',
    ])
  })

  it('⭐⭐ 对话管理（会话）已回到左栏 ⇒ 设置页不再重复放会话分组/会话列表', () => {
    renderSettings()
    expect(screen.queryByTestId('settings-group-conversations')).toBeNull()
    expect(screen.queryByTestId('sidebar-embedded')).toBeNull()
  })

  it('⭐⭐ 静态视图入口都渲染出来, 点击后 onNavigate 收到原 view id', () => {
    const seen: View[] = []
    renderSettings({ onNavigate: (v) => seen.push(v) })
    for (const v of ['ontology', 'extensions'] as View[]) {
      const entry = screen.getByTestId(`settings-entry-${v}`)
      fireEvent.click(entry)
    }
    expect(seen).toEqual(['ontology', 'extensions'])
  })

  it('⭐⭐ 检索配置入口开抽屉 (名字来自 DRAWER_LABELS)', () => {
    renderSettings()
    fireEvent.click(screen.getByTestId('settings-entry-drawer-retrieval-config'))
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })

  it('⭐⭐ 动态列表由原组件承载: 文档/图谱入口都在设置页里', () => {
    renderSettings()
    expect(screen.getByTestId('rail-document-manager')).toBeTruthy()
    expect(screen.getByTestId('rail-graph')).toBeTruthy()
  })

  it('⭐⭐ 虚拟员工入口不在设置页 (它是并列模块, 走左栏顶部模块切换)', () => {
    renderSettings()
    for (const id of [
      'rail-office',
      'rail-chief',
      'rail-employees',
      'settings-entry-orchestration',
      'settings-entry-approvals',
      'settings-entry-observability',
    ]) {
      expect(screen.queryByTestId(id), `设置页不该出现虚拟员工入口 ${id}`).toBeNull()
    }
  })
})

describe('SettingsPage · 分组折叠', () => {
  it('⭐⭐ 默认展开; 点标题折叠后内容消失, 再点展开回来', () => {
    renderSettings()
    const toggle = screen.getByTestId('settings-group-toggle-knowledge')
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByTestId('settings-entry-ontology')).toBeTruthy()

    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByTestId('settings-entry-ontology')).toBeNull()
    // 其它分组不受影响
    expect(screen.getByTestId('settings-entry-extensions')).toBeTruthy()

    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByTestId('settings-entry-ontology')).toBeTruthy()
  })
})

describe('SettingsPage · 权限码门控', () => {
  it('没有 role:manage ⇒ 管理入口不出现; 有它才出现', () => {
    const first = renderSettings()
    expect(screen.queryByTestId('settings-entry-admin')).toBeNull()
    expect(screen.getByTestId('settings-entry-extensions')).toBeTruthy()
    first.unmount()

    useAuthStore.setState({
      user: { id: 'u2', username: 'admin', roles: ['role_custom'], permissions: ['role:manage'] } as any,
    })
    renderSettings()
    expect(screen.getByTestId('settings-entry-admin')).toBeTruthy()
  })
})
