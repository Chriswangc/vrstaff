/**
 * ============================================================
 * alignmentsPage.test.tsx — 对齐复核页 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. 对齐映射渲染, 置信度 < 0.95 明确标注「低于 0.95」;
 *   2. 批准/驳回 → 调 reviewAlignment(id, decision, bundle.version);
 *   3. 无 ontology:manage 权限 → 只读提示 + 无批准/驳回按钮;
 *   4. 取不到契约 → FetchNotice(error) (不是空列表)。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import AlignmentsPage from '../src/components/pages/AlignmentsPage'
import { useAuthStore } from '../src/stores/auth'

const ontApi = vi.hoisted(() => ({
  getContract: vi.fn(),
  reviewAlignment: vi.fn(),
}))

vi.mock('../src/api/ontologyContract', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, getContract: ontApi.getContract, reviewAlignment: ontApi.reviewAlignment }
})

const VERSION = 'v-align-0001'

function bundle(review = 'pending') {
  return {
    version: VERSION,
    path: 'packs/equipment_ops/ontology.yaml',
    yaml: 'version: 1',
    contract: {
      version: '1',
      alignments: [
        {
          id: 'map-temp-k-c',
          from: '设备.温度',
          to: 'measurement.temp',
          type: 'equivalent',
          confidence: 0.736,
          review,
        },
      ],
    },
  }
}

function renderPage() {
  return render(
    <AntApp>
      <AlignmentsPage />
    </AntApp>,
  )
}

beforeEach(() => {
  ontApi.getContract.mockReset()
  ontApi.reviewAlignment.mockReset()
  useAuthStore.setState({
    user: { id: 'u1', username: 'admin', roles: ['admin'], permissions: ['ontology:manage'] } as any,
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('AlignmentsPage · 对齐复核', () => {
  it('低置信度映射明确标注「低于 0.95」', async () => {
    ontApi.getContract.mockResolvedValue(bundle())
    renderPage()
    expect(await screen.findByText('map-temp-k-c')).toBeTruthy()
    expect(screen.getByText(/低于 0\.95/)).toBeTruthy()
  })

  it('点击批准 → reviewAlignment(id, "approved", version)', async () => {
    ontApi.getContract.mockResolvedValue(bundle())
    ontApi.reviewAlignment.mockResolvedValue(bundle('approved'))
    renderPage()
    await screen.findByText('map-temp-k-c')
    fireEvent.click(screen.getByRole('button', { name: /批\s*准/ }))
    await waitFor(() => {
      expect(ontApi.reviewAlignment).toHaveBeenCalledWith('map-temp-k-c', 'approved', VERSION)
    })
  })

  it('点击驳回 → reviewAlignment(id, "rejected", version)', async () => {
    ontApi.getContract.mockResolvedValue(bundle())
    ontApi.reviewAlignment.mockResolvedValue(bundle('rejected'))
    renderPage()
    await screen.findByText('map-temp-k-c')
    fireEvent.click(screen.getByRole('button', { name: /驳\s*回/ }))
    await waitFor(() => {
      expect(ontApi.reviewAlignment).toHaveBeenCalledWith('map-temp-k-c', 'rejected', VERSION)
    })
  })

  it('无权限 → 只读提示 + 不出现批准/驳回按钮', async () => {
    useAuthStore.setState({
      user: { id: 'u2', username: 'viewer', roles: ['viewer'], permissions: [] } as any,
    })
    ontApi.getContract.mockResolvedValue(bundle())
    renderPage()
    await screen.findByText('map-temp-k-c')
    expect(screen.getByText('只读（需要 ontology:manage 才能复核）')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /批\s*准/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /驳\s*回/ })).toBeNull()
  })

  it('取不到契约 → FetchNotice(error)', async () => {
    ontApi.getContract.mockRejectedValue(new Error('契约不可达'))
    renderPage()
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('契约不可达')
  })
})
