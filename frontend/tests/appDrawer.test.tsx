/**
 * ============================================================
 * appDrawer.test.tsx — 全局抽屉守卫 (S5 设备详情抽屉)
 * ============================================================
 *
 * ⭐ 守的是**效果** (不是机制):
 *   1. 设备详情抽屉的内容真的在抽屉里 (姓名 / 编号 / 状态), 不是空标题;
 *   2. 全页面只有一个抽屉 (嵌套抽屉会让外层看起来是空的);
 *   3. 详情取不到 → 显式「取不到」+ 重试 (不是空列表);
 *   4. 抽屉非模态 (无全屏遮罩) —— 左栏仍可点。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import AppDrawer from '../src/components/AppDrawer'
import { useDrawerStore } from '../src/stores/drawer'

const opsApi = vi.hoisted(() => ({
  getDeviceDetail: vi.fn(),
}))

vi.mock('../src/api/operations', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, getDeviceDetail: opsApi.getDeviceDetail }
})

function detail() {
  return {
    equipment: {
      asset_no: 'EQ-0001',
      name: '1 号循环水泵',
      category: '泵类',
      criticality: 'A',
      location: '一车间',
      parent_asset_no: null,
      state: null,
      measurement_points: [],
    },
    state: { asset_no: 'EQ-0001', state: 'running', updated_at: '2026-12-16T08:00:00Z' },
    latest_values: {},
    series: {},
    alarms: [],
    work_orders: [],
    inspections: [],
    topology: { parent: null, children: [] },
  }
}

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  opsApi.getDeviceDetail.mockReset()
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('⭐ 设备详情抽屉: 内容必须真的在抽屉里', () => {
  it('⭐⭐ 抽屉里能看到设备名称与编号 (不是只有一个空标题)', async () => {
    opsApi.getDeviceDetail.mockResolvedValue(detail())
    useDrawerStore.setState({ kind: 'device', payload: { assetNo: 'EQ-0001' } })
    render(<AppDrawer />)

    const drawer = screen.getByTestId('app-drawer-device')
    expect(drawer).toBeTruthy()
    await waitFor(() => {
      expect(within(drawer).getByText('1 号循环水泵')).toBeTruthy()
    })
    expect(within(drawer).getAllByText('EQ-0001').length, '抽屉里应能看到设备编号').toBeGreaterThan(0)
  })

  it('⭐⭐ 全页面只有一个抽屉', async () => {
    opsApi.getDeviceDetail.mockResolvedValue(detail())
    useDrawerStore.setState({ kind: 'device', payload: { assetNo: 'EQ-0001' } })
    render(<AppDrawer />)
    await waitFor(() => {
      expect(screen.getByText('1 号循环水泵')).toBeTruthy()
    })
    expect(document.querySelectorAll('.ant-drawer').length).toBe(1)
  })

  it('详情取不到 → 显式「取不到」+ 重试 (不是空列表冒充没有)', async () => {
    opsApi.getDeviceDetail.mockRejectedValue(new Error('boom'))
    useDrawerStore.setState({ kind: 'device', payload: { assetNo: 'EQ-0001' } })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('boom')
  })

  it('抽屉是非模态的 (没有全屏遮罩)', async () => {
    opsApi.getDeviceDetail.mockResolvedValue(detail())
    useDrawerStore.setState({ kind: 'device', payload: { assetNo: 'EQ-0001' } })
    render(<AppDrawer />)
    await waitFor(() => {
      expect(screen.getByText('1 号循环水泵')).toBeTruthy()
    })
    expect(document.querySelectorAll('.ant-drawer-mask').length).toBe(0)
  })
})
