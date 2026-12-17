/**
 * ============================================================
 * drawerNaming.test.tsx — 同一目的地只有一个名字 (S5)
 * ============================================================
 *
 * ⭐ 守的是: 抽屉目的地的名字只写一份 (views.ts::DRAWER_LABELS);
 *   设置页入口与抽屉标题都不许自己抄一份字面量 (抄了就会漂)。
 */

import { describe, it, expect, beforeEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import SettingsPage from '../src/components/SettingsPage'
import AppDrawer from '../src/components/AppDrawer'
import { useDrawerStore } from '../src/stores/drawer'
import { useAuthStore } from '../src/stores/auth'
import { DRAWER_LABELS } from '../src/views'

const SRC = join(__dirname, '..', 'src')

const CONSUMERS: { file: string; label: string }[] = [
  { file: join(SRC, 'components', 'SettingsPage.tsx'), label: '设置页入口' },
  { file: join(SRC, 'components', 'AppDrawer.tsx'), label: '抽屉标题' },
]

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: { id: 'u1', username: 'u1', roles: ['viewer'], permissions: [] } as any })
})

describe('抽屉目的地的名字只有一个出处', () => {
  it('⭐⭐⭐ 注册表里有全部 5 种抽屉目的地的名字', () => {
    const kinds: (keyof typeof DRAWER_LABELS)[] = [
      'document',
      'graph',
      'retrieval-config',
      'notification',
      'device',
    ]
    for (const kind of kinds) {
      expect(DRAWER_LABELS[kind], `${kind} 没有名字`).toBeTruthy()
    }
    expect(Object.keys(DRAWER_LABELS).sort()).toEqual([...kinds].sort())
  })

  it('⭐⭐⭐ 两个界面都不许自己抄一份字面量 (抄了就会漂)', () => {
    for (const c of CONSUMERS) {
      const src = readFileSync(c.file, 'utf-8')
      expect(src, `${c.label} 没有引用 DRAWER_LABELS`).toContain('DRAWER_LABELS')
      expect(
        src,
        `${c.label} 里还写着「检索配置」字面量 ⇒ 名字有第二份出处`,
      ).not.toMatch(/['"]全局配置['"]|['"]检索配置['"]/)
    }
  })

  it('⭐⭐⭐ 设置页入口的名字 = 注册表里的名字', () => {
    render(
      <AntApp>
        <SettingsPage onNavigate={() => {}} />
      </AntApp>,
    )
    const item = screen.getByTestId('settings-entry-drawer-retrieval-config')
    expect(item.textContent?.trim()).toBe(DRAWER_LABELS['retrieval-config'])
  })

  it('⭐⭐⭐ 抽屉标题 = 注册表里的名字', async () => {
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
        <SettingsPage onNavigate={() => {}} />
      </AntApp>,
    )
    screen.getByTestId('settings-entry-drawer-retrieval-config').click()
    expect(useDrawerStore.getState().kind).toBe('retrieval-config')
  })
})
