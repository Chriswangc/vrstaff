/**
 * appShell.test.tsx — 新外壳的行为守卫
 *
 * 覆盖菜单权限、当前项高亮、桌面折叠、窄屏抽屉自动收起与 URL 驱动标题。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

vi.mock('../src/components/AppDrawer', () => ({ default: () => null }))
vi.mock('../src/components/layout/NotificationBell', () => ({
  default: () => <div data-testid="notification-bell-stub" />,
}))

import AppSidebar from '../src/components/layout/AppSidebar'
import AppLayout from '../src/layouts/AppLayout'
import { useAuthStore } from '../src/stores/auth'

function user(permissions: string[]) {
  return { id: 'u1', username: 'tester', roles: ['viewer'], permissions }
}

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>
}

beforeEach(() => {
  Object.defineProperty(window, 'innerWidth', { value: 1024, configurable: true })
  useAuthStore.setState({ user: user(['task:read', 'equipment:read', 'role:manage']) })
})

afterEach(() => {
  cleanup()
})

describe('AppSidebar', () => {
  it('桌面侧栏显示已授权业务域、当前域高亮并进入域内首页', () => {
    const onNavigate = vi.fn()
    render(
      <AppSidebar
        currentView="devices"
        permissions={['equipment:read', 'task:read']}
        collapsed={false}
        narrow={false}
        mobileOpen={false}
        onNavigate={onNavigate}
        onMobileClose={() => {}}
      />,
    )
    expect(screen.getByTestId('nav-domain-equipment').getAttribute('aria-current')).toBe('page')
    expect(screen.queryByTestId('nav-domain-finance')).toBeNull()

    fireEvent.click(screen.getByTestId('nav-domain-governance'))
    expect(onNavigate).toHaveBeenCalledWith('tasks')
  })

  it('折叠后仍以图标按钮可达，文案由 aria-label 保留', () => {
    render(
      <AppSidebar
        currentView="chat"
        permissions={['equipment:read']}
        collapsed
        narrow={false}
        mobileOpen={false}
        onNavigate={() => {}}
        onMobileClose={() => {}}
      />,
    )
    const automation = screen.getByTestId('nav-domain-automation')
    expect(automation.getAttribute('aria-label')).toBe('知识与自动化')
    expect(automation.textContent).not.toContain('知识与自动化')
  })
})

describe('AppLayout', () => {
  it('桌面端由顶栏折叠侧栏，URL 和页面标题同步变化', async () => {
    render(
      <MemoryRouter initialEntries={['/ai']}>
        <AppLayout>
          <Routes>
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </AppLayout>
      </MemoryRouter>,
    )

    expect(screen.getByTestId('app-header-title').textContent).toBe('AI 工作台')
    expect(screen.getByTestId('sidebar-toggle').getAttribute('aria-label')).toBe('折叠侧栏')
    fireEvent.click(screen.getByTestId('sidebar-toggle'))
    expect(screen.getByTestId('sidebar-toggle').getAttribute('aria-label')).toBe('展开侧栏')

    fireEvent.click(screen.getByTestId('nav-domain-equipment'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/ops/devices'))
    expect(screen.getByTestId('app-header-title').textContent).toBe('设备台账')
  })

  it('390px：侧栏改为抽屉，选页后自动收起并保留 URL', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 390, configurable: true })
    render(
      <MemoryRouter initialEntries={['/ops/devices']}>
        <AppLayout>
          <Routes>
            <Route path="*" element={<LocationProbe />} />
          </Routes>
        </AppLayout>
      </MemoryRouter>,
    )

    const toggle = screen.getByTestId('sidebar-toggle')
    expect(toggle.getAttribute('aria-label')).toBe('打开导航菜单')
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')

    fireEvent.click(screen.getByTestId('nav-domain-governance'))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/system/agent-tasks'))
    await waitFor(() => expect(toggle.getAttribute('aria-expanded')).toBe('false'))
    expect(screen.getByTestId('app-header-title').textContent).toBe('智能体任务')
  })

  it('旧外壳 testid 在产品源码中清零', async () => {
    const { readFileSync, readdirSync, statSync } = await import('node:fs')
    const { join } = await import('node:path')
    const root = join(__dirname, '..', 'src')
    const files: string[] = []
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        const path = join(dir, name)
        if (statSync(path).isDirectory()) walk(path)
        else if (/\.(ts|tsx|css)$/.test(name)) files.push(path)
      }
    }
    walk(root)
    const blob = files.map((file) => readFileSync(file, 'utf8')).join('\n')
    expect(blob).not.toMatch(/data-testid=["'{`]rail-(?:view|group|settings|document|doc|conversations|graph)/)
    expect(blob).not.toMatch(/data-testid=["'{`]topnav-/)
    expect(blob).not.toMatch(/data-testid=["'{`]message-dock/)
  })
})
