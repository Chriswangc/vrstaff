/**
 * ============================================================
 * settingsPage.test.tsx — 设置页 (知识库模式其余入口) 守卫
 * ============================================================
 *
 * 守的性质 (2026-12-15 布局调整):
 *   1. 其余功能入口都按 SETTINGS_GROUPS 分组住在设置页里;
 *   2. 分组可折叠/展开 (aria-expanded + 内容真消失/回来);
 *   3. 点页面入口 → onNavigate 收到原 view id;
 *   4. 动态列表 (会话 / 文档 / 工位) 仍由原组件承载 —— 不复制第二份;
 *   5. 管理入口按 role:manage 权限码过滤。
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
      <SettingsPage activeEmployeeId={null} onNavigate={() => {}} onOpenEmployee={() => {}} {...over} />
    </AntApp>,
  )
}

describe('SettingsPage · 分组与入口', () => {
  it('⭐⭐ 设置页包含全部声明的分组', () => {
    renderSettings()
    for (const g of SETTINGS_GROUPS) {
      expect(screen.getByTestId(`settings-group-${g.id}`), `缺分组 ${g.id}`).toBeTruthy()
      expect(screen.getByTestId(`settings-group-toggle-${g.id}`)).toBeTruthy()
    }
  })

  it('⭐⭐ 静态视图入口都渲染出来, 点击后 onNavigate 收到原 view id', () => {
    const seen: View[] = []
    renderSettings({ onNavigate: (v) => seen.push(v) })
    for (const v of ['ontology', 'orchestration', 'approvals', 'observability', 'extensions'] as View[]) {
      const entry = screen.getByTestId(`settings-entry-${v}`)
      fireEvent.click(entry)
    }
    expect(seen).toEqual(['ontology', 'orchestration', 'approvals', 'observability', 'extensions'])
  })

  it('⭐⭐ 检索配置入口开抽屉 (名字来自 DRAWER_LABELS)', () => {
    renderSettings()
    fireEvent.click(screen.getByTestId('settings-entry-drawer-retrieval-config'))
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })

  it('⭐⭐ 动态列表由原组件承载: 会话/文档/工位入口都在设置页里', () => {
    renderSettings()
    expect(screen.getByTestId('sidebar-embedded')).toBeTruthy()
    expect(screen.getByTestId('rail-document-manager')).toBeTruthy()
    expect(screen.getByTestId('rail-graph')).toBeTruthy()
    expect(screen.getByTestId('rail-office')).toBeTruthy()
    expect(screen.getByTestId('rail-chief')).toBeTruthy()
    expect(screen.getByTestId('rail-employees')).toBeTruthy()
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
