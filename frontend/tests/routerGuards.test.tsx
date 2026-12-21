/**
 * routerGuards.test.tsx — 登录回跳、权限回退与 URL 守卫
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import App from '../src/App'
import PermissionRoute from '../src/router/PermissionRoute'
import {
  landingPath,
  documentTarget,
  loginPath,
  postLoginTarget,
  safeRedirect,
} from '../src/router/guards'
import { useAuthStore } from '../src/stores/auth'

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>
}

beforeEach(() => {
  localStorage.clear()
  useAuthStore.setState({ user: null, mustChangePassword: false })
})

afterEach(() => {
  cleanup()
})

describe('登录与回跳纯规则', () => {
  it('只放行站内单斜杠路径', () => {
    expect(safeRedirect('/ops/devices?detail=A-1')).toBe('/ops/devices?detail=A-1')
    expect(safeRedirect('//evil.example/x')).toBeNull()
    expect(safeRedirect('https://evil.example')).toBeNull()
    expect(safeRedirect('/login?redirect=/x')).toBeNull()
    expect(safeRedirect(null)).toBeNull()
  })

  // ⭐ 2026-12-21 评审修复: 反斜杠/控制字符会被 URL 解析器归一成协议相对地址。
  it('反斜杠、控制字符与 /login/ 尾巴一律拒绝', () => {
    expect(safeRedirect('/\\evil.example')).toBeNull()
    expect(safeRedirect('/\tevil')).toBeNull()
    expect(safeRedirect('/%5Cevil.example'.replace('%5C', '\\'))).toBeNull()
    expect(safeRedirect('/login/')).toBeNull()
    expect(postLoginTarget('?redirect=%2F%5Cevil.example')).toBe('/workspace')
  })

  it('登录后回安全目标，否则去落地页 /workspace', () => {
    expect(landingPath()).toBe('/workspace')
    expect(postLoginTarget('?redirect=%2Fops%2Fdevices')).toBe('/ops/devices')
    expect(postLoginTarget('?redirect=https%3A%2F%2Fevil.example')).toBe('/workspace')
    expect(postLoginTarget('')).toBe('/workspace')
  })

  it('loginPath 保留原路径与查询串', () => {
    expect(loginPath('/ops/devices?tab=alarm')).toBe(
      '/login?redirect=%2Fops%2Fdevices%3Ftab%3Dalarm',
    )
  })

  it('引用来源同时给出文档页路径与抽屉里的文档 id', () => {
    expect(documentTarget('doc-42')).toEqual({
      path: '/documents',
      drawer: 'document',
      payload: { docId: 'doc-42' },
    })
  })
})

describe('路由守卫效果', () => {
  it('未登录访问受保护 URL → 去登录页并携带 redirect', async () => {
    render(
      <MemoryRouter initialEntries={['/ops/devices?tab=alarm']}>
        <App />
        <LocationProbe />
      </MemoryRouter>,
    )
    expect(screen.getByTestId('location').textContent).toBe(
      '/login?redirect=%2Fops%2Fdevices%3Ftab%3Dalarm',
    )
    expect(screen.getByRole('button', { name: /登\s*录/ })).toBeTruthy()
  })

  it('无权限访问 → 回 /workspace，受保护内容不渲染', async () => {
    useAuthStore.setState({ user: { id: 'u1', username: 'viewer', roles: ['viewer'], permissions: [] } })
    render(
      <MemoryRouter initialEntries={['/ops/devices']}>
        <Routes>
          <Route
            path="/ops/devices"
            element={
              <PermissionRoute view="devices">
                <div data-testid="secret-devices">设备列表</div>
              </PermissionRoute>
            }
          />
          <Route path="/workspace" element={<div data-testid="landing">工作台</div>} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>,
    )
    expect(screen.getByTestId('location').textContent).toBe('/workspace')
    expect(screen.getByTestId('landing')).toBeTruthy()
    expect(screen.queryByTestId('secret-devices')).toBeNull()
  })

  it('有对应权限码时放行页面', () => {
    useAuthStore.setState({
      user: { id: 'u1', username: 'ops', roles: ['editor'], permissions: ['equipment:read'] },
    })
    render(
      <MemoryRouter initialEntries={['/ops/devices']}>
        <Routes>
          <Route
            path="/ops/devices"
            element={
              <PermissionRoute view="devices">
                <div data-testid="secret-devices">设备列表</div>
              </PermissionRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.getByTestId('secret-devices')).toBeTruthy()
  })
})
