/**
 * ============================================================
 * draftImportPage.test.tsx — AO 离线初稿导入页 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. 挂载时**不自动调用** AO 初稿导入 (必须由按钮触发);
 *   2. 点击「发起初稿导入」→ draftImport({ baseVersion });
 *   3. 成功 → 展示草案 id / diff / warnings / limitations / draft.yaml;
 *   4. 上游失败 (503) → 显示 错误码/上游状态/端点 (不假装没有);
 *   5. 无 ontology:manage 权限 → 按钮禁用 + 只读提示。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import { MemoryRouter } from 'react-router-dom'
import DraftImportPage from '../src/components/pages/DraftImportPage'
import { ContractApiError } from '../src/api/ontologyContract'
import { useAuthStore } from '../src/stores/auth'

const ontApi = vi.hoisted(() => ({
  getContract: vi.fn(),
  draftImport: vi.fn(),
}))

vi.mock('../src/api/ontologyContract', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, getContract: ontApi.getContract, draftImport: ontApi.draftImport }
})

function renderPage() {
  return render(
    <MemoryRouter>
      <AntApp>
        <DraftImportPage />
      </AntApp>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  ontApi.getContract.mockReset()
  ontApi.draftImport.mockReset()
  ontApi.getContract.mockResolvedValue({
    version: 'v-base-0001',
    path: 'packs/equipment_ops/ontology.yaml',
    yaml: 'version: 1',
    contract: { version: '1' },
  })
  useAuthStore.setState({
    user: { id: 'u1', username: 'admin', roles: ['admin'], permissions: ['ontology:manage'] } as any,
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('DraftImportPage · AO 离线初稿导入', () => {
  it('挂载时不自动调用 AO 初稿导入 (必须由按钮触发)', async () => {
    renderPage()
    await waitFor(() => {
      expect(ontApi.getContract).toHaveBeenCalled()
    })
    expect(screen.getByText(/点击右上角「发起初稿导入」生成 AO 草案/)).toBeTruthy()
    expect(ontApi.draftImport).not.toHaveBeenCalled()
  })

  it('点击「发起初稿导入」→ 展示草案 / diff / warnings / limitations / yaml', async () => {
    ontApi.draftImport.mockResolvedValue({
      draft_id: 'draft-7',
      base_version: 'v-base-0001',
      draft_yaml: 'version: 2\nobjects: []\n',
      diff: [{ section: 'objects', id: 'tank', change: 'added', fields: ['label'] }],
      warnings: ['存在未映射术语：罐区'],
      limitations: ['AO 上游只返回了部分关系'],
      saved_to: '/data/drafts/draft-7.yaml',
    })
    renderPage()
    await screen.findByText('v-base-0001')
    fireEvent.click(screen.getByText('发起初稿导入'))
    await waitFor(() => {
      expect(ontApi.draftImport).toHaveBeenCalledWith({ baseVersion: 'v-base-0001' })
    })
    expect(await screen.findByText('draft-7')).toBeTruthy()
    expect(screen.getByText('结构差异')).toBeTruthy()
    expect(screen.getByText('tank')).toBeTruthy()
    expect(screen.getByText('存在未映射术语：罐区')).toBeTruthy()
    expect(screen.getByText('AO 上游只返回了部分关系')).toBeTruthy()
    expect(screen.getByText('draft.yaml')).toBeTruthy()
  })

  it('上游 503 → 显示错误码 + 上游状态 + 端点', async () => {
    ontApi.draftImport.mockRejectedValue(
      new ContractApiError(
        503,
        {
          error: 'ontology_not_configured',
          hint: 'AO 未配置',
          upstream_status: 503,
          endpoint: 'http://ao:8080/api/ontology',
        },
        'AO 未配置',
      ),
    )
    renderPage()
    fireEvent.click(screen.getByText('发起初稿导入'))
    const err = await screen.findByTestId('draft-import-error')
    expect(err.textContent).toContain('AO 未配置（503）')
    expect(err.textContent).toContain('上游状态 503')
    expect(err.textContent).toContain('端点 http://ao:8080/api/ontology')
  })

  it('无 ontology:manage 权限 → 按钮禁用 + 只读提示', async () => {
    useAuthStore.setState({
      user: { id: 'u2', username: 'viewer', roles: ['viewer'], permissions: [] } as any,
    })
    renderPage()
    await screen.findByText('只读：需要 ontology:manage 权限才能发起导入')
    const btn = screen.getByText('发起初稿导入').closest('button')
    expect(btn?.disabled).toBe(true)
  })
})
