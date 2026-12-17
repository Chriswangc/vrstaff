/**
 * moduleRail.test.tsx — 应用左栏守卫 (S5 单模块「运维工作台」)
 *
 * 守的是左栏契约:
 *   1. 单模块头部「运维工作台」—— 双模块切换器已退役;
 *   2. 分组固定六组: 会话(列表) / 运行 / 资产 / 知识(列表) / 语义 / 系统;
 *   3. 画布条目 testid 齐全, 点击 → onNavigate(view);
 *   4. docs / graph 不在静态画布条目里 (它们由文档列表分组开右抽屉);
 *   5. 底部唯一「设置」入口, 设置区高亮;
 *   6. 折叠态只出图标 (aria-label 仍可访问); 窄屏覆盖层带遮罩可点收。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import ModuleRail from '../src/shell/ModuleRail'
import { useAuthStore } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'
import { useConversationStore } from '../src/stores/conversation'
import type { View } from '../src/views'

vi.mock('../src/api/documents', () => ({
  getDocuments: vi.fn(async () => ({ documents: [] })),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateDocumentPermissions: vi.fn(),
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

function renderRail(over: Partial<React.ComponentProps<typeof ModuleRail>> = {}) {
  const props: React.ComponentProps<typeof ModuleRail> = {
    view: 'chat',
    collapsed: false,
    onCollapsedChange: () => {},
    onNavigate: () => {},
    ...over,
  }
  return { props, ...render(<ModuleRail {...props} />) }
}

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'] } as any })
  useConversationStore.setState({ conversations: [], activeConversationId: null })
})

describe('ModuleRail · 单模块与分组', () => {
  it('⭐ 头部是「运维工作台」, 没有双模块切换器', () => {
    const { container } = renderRail()
    expect(container.querySelector('.module-rail-brand')?.textContent).toBe('运维工作台')
    expect(screen.queryByTestId('module-switch-knowledge')).toBeNull()
    expect(screen.queryByTestId('module-switch-workforce')).toBeNull()
  })

  it('⭐⭐ 左栏六组都在: 会话 / 运行 / 资产 / 知识 / 语义 / 系统', () => {
    renderRail()
    for (const title of ['会话', '运行', '资产', '知识', '语义', '系统']) {
      expect(screen.getByTestId(`rail-group-${title}`), `缺分组 ${title}`).toBeTruthy()
    }
    // 多条目组有标题; 单条目组 (资产/系统) 隐藏组标题
    expect(screen.getByTestId('rail-group-title-会话')).toBeTruthy()
    expect(screen.getByTestId('rail-group-title-运行')).toBeTruthy()
    expect(screen.getByTestId('rail-group-title-语义')).toBeTruthy()
    expect(screen.queryByTestId('rail-group-title-资产')).toBeNull()
    expect(screen.queryByTestId('rail-group-title-系统')).toBeNull()
  })

  it('⭐⭐ 画布条目 testid 齐全, 点击 → onNavigate', () => {
    const seen: View[] = []
    renderRail({ onNavigate: (v) => seen.push(v) })
    const views: View[] = [
      'chat',
      'tasks',
      'approvals',
      'devices',
      'ontology',
      'alignments',
      'mechanism',
      'draft-import',
      'observability',
    ]
    for (const v of views) {
      const el = screen.getByTestId(`rail-view-${v}`)
      expect(el, `缺条目 rail-view-${v}`).toBeTruthy()
      fireEvent.click(el)
    }
    expect(seen).toEqual(views)
  })

  it('⭐ docs / graph 不是静态画布条目 (由文档列表分组开右抽屉)', () => {
    renderRail()
    expect(screen.queryByTestId('rail-view-docs')).toBeNull()
    expect(screen.queryByTestId('rail-view-graph')).toBeNull()
    expect(screen.getByTestId('rail-graph')).toBeTruthy()
  })

  it('⭐ 会话列表内嵌 Sidebar (新建会话 + 搜索), 沉浸滚动类在左栏主体上', () => {
    const { container } = renderRail()
    expect(screen.getByTestId('rail-group-title-会话')).toBeTruthy()
    expect(screen.getByTestId('sidebar-embedded')).toBeTruthy()
    expect(screen.getByRole('button', { name: /新建会话/ })).toBeTruthy()
    expect(screen.getByPlaceholderText('搜索历史会话')).toBeTruthy()
    expect(container.querySelector('.module-rail-body-immersive')).toBeTruthy()
  })

  it('⭐⭐ 在非对话画布上点「新建会话」→ onNavigate(chat)', () => {
    const seen: View[] = []
    renderRail({ view: 'settings', onNavigate: (v) => seen.push(v) })
    fireEvent.click(screen.getByRole('button', { name: /新建会话/ }))
    expect(seen).toEqual(['chat'])
  })
})

describe('ModuleRail · 设置入口与折叠', () => {
  it('⭐ 底部唯一设置入口; 点它 → onNavigate(settings); 设置区高亮', () => {
    const seen: View[] = []
    const { container } = renderRail({ view: 'extensions', onNavigate: (v) => seen.push(v) })
    const settings = screen.getByTestId('rail-settings')
    fireEvent.click(settings)
    expect(seen).toEqual(['settings'])
    expect(settings.getAttribute('aria-current')).toBe('page')
    expect(container.querySelectorAll('.module-rail-foot .rail-item').length).toBe(1)
  })

  it('⭐ 折叠态只出图标, aria-label 仍可访问', () => {
    renderRail({ collapsed: true })
    const devices = screen.getByTestId('rail-view-devices')
    expect(devices.getAttribute('aria-label')).toBe('设备台账')
    expect(devices.textContent ?? '').not.toContain('设备台账')
    expect(screen.queryByTestId('rail-group-title-运行')).toBeNull()
  })

  it('⭐⭐ 窄屏覆盖层: 展开时出遮罩, 点遮罩 → onOverlayClose', () => {
    let closed = 0
    const first = renderRail({ overlay: true, overlayOpen: true, onOverlayClose: () => { closed += 1 } })
    fireEvent.click(screen.getByTestId('module-rail-scrim'))
    expect(closed).toBe(1)
    first.unmount()

    renderRail({ overlay: true, overlayOpen: false })
    expect(screen.queryByTestId('module-rail-scrim')).toBeNull()
  })
})
