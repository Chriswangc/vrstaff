/**
 * ============================================================
 * settingsPage.test.tsx — 设置页 (S5 单模块运维工作台) 守卫
 * ============================================================
 *
 * 守的性质:
 *   1. 设置页按 SETTINGS_GROUPS 渲染分组 (S5: 仅「系统与检索」1 组);
 *   2. 分组可折叠/展开 (aria-expanded + 内容真消失/回来);
 *   3. 点静态入口 → onNavigate 收到原 view id;
 *   4. 抽屉型入口 (检索配置) 开全局抽屉;
 *   5. 管理入口按 role:manage 权限码过滤;
 *   6. 会话/设备/语义入口不在设置页 (它们在左栏分组里)。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { App as AntApp } from 'antd'
import SettingsPage from '../src/components/SettingsPage'
import { useAuthStore } from '../src/stores/auth'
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
  it('⭐⭐ 设置页包含全部声明的分组 (S5: 系统与检索)', () => {
    renderSettings()
    for (const g of SETTINGS_GROUPS) {
      expect(screen.getByTestId(`settings-group-${g.id}`), `缺分组 ${g.id}`).toBeTruthy()
      expect(screen.getByTestId(`settings-group-toggle-${g.id}`)).toBeTruthy()
    }
    expect(SETTINGS_GROUPS.map((g) => g.id)).toEqual(['system'])
  })

  it('⭐⭐ 会话列表不在设置页 (它在左栏会话分组)', () => {
    renderSettings()
    expect(screen.queryByTestId('sidebar-embedded')).toBeNull()
  })

  it('⭐⭐ 静态视图入口都渲染出来, 点击后 onNavigate 收到原 view id', () => {
    const seen: View[] = []
    useAuthStore.setState({
      user: { id: 'u2', username: 'admin', roles: ['admin'], permissions: ['role:manage'] } as any,
    })
    renderSettings({ onNavigate: (v) => seen.push(v) })
    for (const v of ['extensions', 'admin'] as View[]) {
      fireEvent.click(screen.getByTestId(`settings-entry-${v}`))
    }
    expect(seen).toEqual(['extensions', 'admin'])
  })

  it('⭐⭐ 检索配置入口开抽屉 (名字来自 DRAWER_LABELS)', () => {
    renderSettings()
    fireEvent.click(screen.getByTestId('settings-entry-drawer-retrieval-config'))
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })

  it('⭐⭐ 设备/语义/会话入口不在设置页 (它们在左栏分组里)', () => {
    renderSettings()
    for (const id of [
      'settings-entry-devices',
      'settings-entry-ontology',
      'settings-entry-tasks',
      'settings-entry-observability',
    ]) {
      expect(screen.queryByTestId(id), `设置页不该出现 ${id}`).toBeNull()
    }
  })
})

describe('SettingsPage · 分组折叠', () => {
  it('⭐⭐ 默认展开; 点标题折叠后内容消失, 再点展开回来', () => {
    renderSettings()
    const toggle = screen.getByTestId('settings-group-toggle-system')
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByTestId('settings-entry-extensions')).toBeTruthy()

    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByTestId('settings-entry-extensions')).toBeNull()

    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByTestId('settings-entry-extensions')).toBeTruthy()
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
