/**
 * ============================================================
 * ontologyContractPage.test.tsx — 本体契约页 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. 契约正文真的渲染 (版本 / 对象计数 / 对象 ID);
 *   2. 保存修订: 用当前 bundle.version 作 base_version + YAML 原文;
 *   3. 403/409 等契约错误 → 显示后端 message (不是静默失败);
 *   4. 无 ontology:manage 权限 → 只读, 不出现「保存修订」按钮。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { App as AntApp } from 'antd'
import OntologyContractPage from '../src/components/pages/OntologyContractPage'
import { ContractApiError } from '../src/api/ontologyContract'
import { useAuthStore } from '../src/stores/auth'

const ontApi = vi.hoisted(() => ({
  getContract: vi.fn(),
  saveContract: vi.fn(),
}))

vi.mock('../src/api/ontologyContract', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, getContract: ontApi.getContract, saveContract: ontApi.saveContract }
})

const VERSION = 'v-0123456789abcdef'

function bundle(yaml = 'version: 1\nobjects: []\n') {
  return {
    version: VERSION,
    path: 'packs/equipment_ops/ontology.yaml',
    yaml,
    contract: {
      version: '1',
      objects: [
        { id: 'equipment', label: '设备' },
        { id: 'work_order', label: '工单' },
      ],
      relations: [],
      constraints: [],
      actions: [],
      states: {},
      alignments: [],
      interlocks: [],
    },
  }
}

function renderPage() {
  return render(
    <AntApp>
      <OntologyContractPage />
    </AntApp>,
  )
}

beforeEach(() => {
  ontApi.getContract.mockReset()
  ontApi.saveContract.mockReset()
  useAuthStore.setState({
    user: { id: 'u1', username: 'admin', roles: ['admin'], permissions: ['ontology:manage'] } as any,
  })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('OntologyContractPage · 契约浏览与保存', () => {
  it('渲染契约元信息与对象/关系计数', async () => {
    ontApi.getContract.mockResolvedValue(bundle())
    renderPage()
    await waitFor(() => {
      expect(ontApi.getContract).toHaveBeenCalled()
    })
    expect(await screen.findByText(/对象 2 · 关系 0/)).toBeTruthy()
    expect(screen.getAllByText('equipment').length).toBeGreaterThan(0)
  })

  it('在 YAML 修订页签保存 → 用当前版本作 base_version + 新 YAML', async () => {
    ontApi.getContract.mockResolvedValue(bundle())
    const nextYaml = 'version: 2\nobjects: []\n'
    ontApi.saveContract.mockResolvedValue(bundle(nextYaml))
    renderPage()
    await screen.findByText(/对象 2/)
    fireEvent.click(screen.getByText('YAML 修订'))
    const area = (await screen.findByLabelText('本体契约 YAML')) as HTMLTextAreaElement
    fireEvent.change(area, { target: { value: nextYaml } })
    fireEvent.click(screen.getByText('保存修订'))
    await waitFor(() => {
      expect(ontApi.saveContract).toHaveBeenCalledWith(VERSION, nextYaml)
    })
  })

  it('保存遇到 409 冲突 → 显示后端错误原文 (不静默)', async () => {
    ontApi.getContract.mockResolvedValue(bundle())
    ontApi.saveContract.mockRejectedValue(
      new ContractApiError(409, { error: 'version_conflict', hint: '版本已被其他人更新' }, '版本已被其他人更新'),
    )
    renderPage()
    await screen.findByText(/对象 2/)
    fireEvent.click(screen.getByText('YAML 修订'))
    const area = await screen.findByLabelText('本体契约 YAML')
    fireEvent.change(area, { target: { value: 'version: 99' } })
    fireEvent.click(screen.getByText('保存修订'))
    expect(await screen.findByText('版本已被其他人更新')).toBeTruthy()
  })

  it('读取契约失败 → FetchNotice(error) 并显示错误消息', async () => {
    ontApi.getContract.mockRejectedValue(new Error('契约文件被拒绝加载'))
    renderPage()
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('契约文件被拒绝加载')
  })

  it('没有 ontology:manage 权限 → 只读提示, 保存按钮禁用', async () => {
    useAuthStore.setState({
      user: { id: 'u2', username: 'viewer', roles: ['viewer'], permissions: [] } as any,
    })
    ontApi.getContract.mockResolvedValue(bundle())
    renderPage()
    await screen.findByText(/对象 2/)
    fireEvent.click(screen.getByText('YAML 修订'))
    expect(await screen.findByText('只读：需要 ontology:manage 权限才能保存')).toBeTruthy()
    const btn = screen.getByText('保存修订').closest('button')
    expect(btn?.disabled).toBe(true)
  })
})
