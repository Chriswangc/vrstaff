/**
 * ============================================================
 * mechanismPage.test.tsx — 机理规则页 (S5)
 * ============================================================
 *
 * 守的性质:
 *   1. `configured: false` → 明说当前包未配置机理规则 (不是空列表);
 *   2. `configured: true` → 渲染阈值规则与故障树;
 *   3. 后端 422 (文件解析失败) → FetchNotice(error) + 原文。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import MechanismPage from '../src/components/pages/MechanismPage'

const opsApi = vi.hoisted(() => ({
  getMechanism: vi.fn(),
}))

vi.mock('../src/api/operations', async (orig) => {
  const actual = (await orig()) as Record<string, unknown>
  return { ...actual, getMechanism: opsApi.getMechanism }
})

beforeEach(() => {
  opsApi.getMechanism.mockReset()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('MechanismPage · 机理规则', () => {
  it('未配置 → 明说「当前领域包未配置机理规则」', async () => {
    opsApi.getMechanism.mockResolvedValue({
      configured: false,
      path: '',
      version: null,
      mechanisms: [],
      fault_trees: [],
    })
    render(<MechanismPage />)
    expect(
      await screen.findByText('当前领域包未配置机理规则（knowledge.mechanism 为空）'),
    ).toBeTruthy()
  })

  it('已配置 → 渲染阈值规则与故障树', async () => {
    opsApi.getMechanism.mockResolvedValue({
      configured: true,
      path: 'packs/equipment_ops/mechanism.yaml',
      version: 1,
      mechanisms: [
        {
          id: 'pump-vib-high',
          label: '泵振动超限',
          kind: 'threshold',
          description: '振动速度超过阈值判异常',
          input: 'vibration',
          op: '>',
          value: 7.1,
          unit: 'mm/s',
          severity: 'high',
          message: '振动超限',
          evidence: 'M-001',
        },
      ],
      fault_trees: [
        {
          id: 'ft-pump-vibration',
          label: '泵振动异常',
          symptom: '泵体振动偏大',
          description: '',
          keywords: ['振动'],
          causes: [{ name: '轴承磨损', description: '轴承间隙增大', evidence: 'M-001' }],
          evidence_required: ['振动趋势'],
          actions: ['停机检查轴承'],
          related_mechanisms: ['pump-vib-high'],
        },
      ],
    })
    render(<MechanismPage />)
    expect(await screen.findByText('pump-vib-high')).toBeTruthy()
    expect(screen.getAllByText('泵振动超限').length).toBeGreaterThan(0)
    expect(screen.getByText(/机理 1 条 · 故障树 1 棵/)).toBeTruthy()
  })

  it('文件解析失败 (422) → FetchNotice(error) + 后端错误原文', async () => {
    opsApi.getMechanism.mockRejectedValue(new Error('机制文件解析失败: 非法公式'))
    render(<MechanismPage />)
    await waitFor(() => {
      expect(screen.getByTestId('fetch-notice').getAttribute('data-phase')).toBe('error')
    })
    expect(screen.getByTestId('fetch-notice-detail').textContent).toContain('机制文件解析失败')
  })
})
