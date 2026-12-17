/**
 * ============================================================
 * devicesPage.test.tsx — 设备台账页 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. 设备行渲染 (编号/名称/状态);
 *   2. 点行 → 开设备详情抽屉 (kind=device + assetNo);
 *   3. 取不到 → 显式「取不到」+ 重试, 不说成"还没有设备";
 *   4. 真空 → 说"这个筛选条件下还没有设备"。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import DevicesPage from '../src/components/pages/DevicesPage'
import { useDrawerStore } from '../src/stores/drawer'

const opsApi = vi.hoisted(() => ({
  getDevices: vi.fn(),
}))

vi.mock('../src/api/operations', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, getDevices: opsApi.getDevices }
})

function device() {
  return {
    asset_no: 'EQ-0001',
    name: '1 号循环水泵',
    category: '泵类',
    criticality: 'A',
    location: '一车间',
    parent_asset_no: null,
    state: { asset_no: 'EQ-0001', state: 'running', updated_at: '2026-12-16T08:00:00Z' },
  }
}

beforeEach(() => {
  opsApi.getDevices.mockReset()
  useDrawerStore.setState({ kind: null, payload: {} })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('DevicesPage · 设备台账', () => {
  it('渲染设备行 (编号/名称/位置) 并显示运行状态', async () => {
    opsApi.getDevices.mockResolvedValue({ devices: [device()], total: 1 })
    render(<DevicesPage />)
    expect(await screen.findByText('1 号循环水泵')).toBeTruthy()
    expect(screen.getAllByText('EQ-0001').length).toBeGreaterThan(0)
    expect(screen.getByText('一车间')).toBeTruthy()
    expect(screen.getByText('running')).toBeTruthy()
  })

  it('点击行 → 打开设备详情抽屉 (kind=device, assetNo)', async () => {
    opsApi.getDevices.mockResolvedValue({ devices: [device()], total: 1 })
    render(<DevicesPage />)
    const name = await screen.findByText('1 号循环水泵')
    fireEvent.click(name)
    await waitFor(() => {
      expect(useDrawerStore.getState().kind).toBe('device')
    })
    expect(useDrawerStore.getState().payload).toEqual({ assetNo: 'EQ-0001' })
  })

  it('取不到 → 显式 FetchNotice(error), 不冒充"还没有设备"', async () => {
    opsApi.getDevices.mockRejectedValue(new Error('后端不可达'))
    render(<DevicesPage />)
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('后端不可达')
    expect(screen.queryByText('这个筛选条件下还没有设备')).toBeNull()
  })

  it('真空 → 明说该筛选下还没有设备', async () => {
    opsApi.getDevices.mockResolvedValue({ devices: [], total: 0 })
    render(<DevicesPage />)
    expect(await screen.findByText('这个筛选条件下还没有设备')).toBeTruthy()
  })
})
