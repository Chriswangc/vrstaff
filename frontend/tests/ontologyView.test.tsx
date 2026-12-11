/**
 * ============================================================
 * ontologyView.test.tsx — 本体主画布的渲染级守卫
 * ============================================================
 *
 * ⭐ 守的是**用户会怎么读** (而不是源码里写了哪个字符串):
 *   · AO 的接入状态**原样**显示 (后端给的 reason 是真话, 不许改写)
 *   · 术语取不到 ⇒ 说「取不到」; 真的没有 ⇒ 才是「还没有术语」
 *   · 没有 ontology:read ⇒ **不发请求**, 明说「没有权限」
 *   · 术语总数取**后端的 total**, 不拿行数顶替
 *   · 点「详情」开的是**本体详情抽屉** (kind = ontology-detail)
 *   · 分区取不到 (AO 用户 id 没配) ⇒ 原样显示那句 503, **不说**「还没有分区」
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react'
import { App as AntApp } from 'antd'

const mockApi = vi.hoisted(() => ({
  getOntologyStatus: vi.fn(),
  listTerms: vi.fn(),
  listSqlAttributes: vi.fn(),
  listConnections: vi.fn(),
  listSnapshots: vi.fn(),
  listZones: vi.fn(),
  getGenerationStatus: vi.fn(),
  getSemanticGraph: vi.fn(),
  getDataGraph: vi.fn(),
  startGeneration: vi.fn(),
  rebuildGeneration: vi.fn(),
  createConnection: vi.fn(),
  deleteConnection: vi.fn(),
  testConnection: vi.fn(),
  getTerm: vi.fn(),
  getTermDetails: vi.fn(),
  listTermColumnAttributes: vi.fn(),
  patchTerm: vi.fn(),
  patchColumnAttribute: vi.fn(),
  createSqlAttribute: vi.fn(),
  updateSqlAttribute: vi.fn(),
  deleteSqlAttribute: vi.fn(),
}))

vi.mock('../src/api/ontology', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/api/ontology')>()
  return { ...actual, ...mockApi }
})

import OntologyView from '../src/components/OntologyView'
import OntologyDataSource from '../src/components/OntologyDataSource'
import { useAuthStore, type UserInfo } from '../src/stores/auth'
import { useDrawerStore } from '../src/stores/drawer'

/** 一个带全部本体权限的用户（后端系统角色 admin/editor 都带这两个码，viewer 不带）。 */
function adminUser(): UserInfo {
  return {
    id: 'u1',
    username: 'admin',
    roles: ['admin'],
    permissions: ['ontology:read', 'ontology:manage'],
  }
}

const STATUS = {
  enabled: true,
  configured: false,
  reachable: false,
  base_url: 'http://ao:3001',
  default_connection: 'orders',
  pack_id: 'it_support',
  reason: 'AO 未配置（AO_BASE_URL / AO_API_TOKEN 至少缺一个）',
}

function renderWithApp(ui: React.ReactElement) {
  return render(<AntApp>{ui}</AntApp>)
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  useDrawerStore.setState({ kind: null, payload: {} })
  useAuthStore.setState({ user: adminUser(), mustChangePassword: false })
  mockApi.getOntologyStatus.mockResolvedValue(STATUS)
  mockApi.listTerms.mockResolvedValue({
    terms: [
      { term_id: 't1', name: '订单', description: '订单实体', name_certified: true },
      { term_id: 't2', name: '客户', description: '客户实体' },
    ],
    total: 42,
  })
  mockApi.listConnections.mockResolvedValue({ data: [], count: 0 })
  mockApi.listSnapshots.mockResolvedValue({ snapshots: [], count: 0 })
  mockApi.listZones.mockResolvedValue([])
  mockApi.getGenerationStatus.mockResolvedValue({ running: false, source: 'ao' })
})

afterEach(() => {
  cleanup()
})

describe('本体主画布 · 状态条', () => {
  it('⭐⭐ AO 的 reason **原样**显示 (后端给的是真话, 不许改写)', async () => {
    renderWithApp(<OntologyView />)
    await waitFor(() =>
      expect(screen.getByTestId('ontology-status-reason').textContent).toContain(
        'AO 未配置（AO_BASE_URL / AO_API_TOKEN 至少缺一个）',
      ),
    )
  })

  it('⭐⭐ AO 不可达 ⇒ 状态条说「AO 不可达」, 不是「AO 可达」', async () => {
    renderWithApp(<OntologyView />)
    await waitFor(() => expect(screen.getByText('AO 不可达')).toBeTruthy())
    expect(screen.queryByText('AO 可达')).toBeFalsy()
  })
})

describe('本体主画布 · 术语表', () => {
  it('⭐⭐ 术语行真的渲染出来了', async () => {
    renderWithApp(<OntologyView />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    expect(screen.getByText('客户')).toBeTruthy()
  })

  it('⭐⭐ 总数取**后端的 total** (42), 不拿行数 (2) 顶替', async () => {
    renderWithApp(<OntologyView />)
    await waitFor(() =>
      expect(screen.getByTestId('ontology-terms-count').textContent).toContain('42'),
    )
    expect(screen.getByTestId('ontology-terms-count').textContent).not.toContain('共 2 条')
  })

  it('⭐⭐⭐ 术语取不到 ⇒ 说「取不到」, **不说**「还没有术语」', async () => {
    mockApi.listTerms.mockRejectedValue(new Error('本体服务未配置'))
    renderWithApp(<OntologyView />)
    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())
    expect(screen.getByText('取不到这份数据')).toBeTruthy()
    expect(screen.queryByText('还没有术语。')).toBeFalsy()
  })

  it('⭐⭐ 真的没有术语 ⇒ 「还没有术语」照常出现 (不能把正常也一起改成取不到)', async () => {
    mockApi.listTerms.mockResolvedValue({ terms: [], total: 0 })
    renderWithApp(<OntologyView />)
    await waitFor(() => expect(screen.getByText('还没有术语。')).toBeTruthy())
    expect(screen.queryByText('取不到这份数据')).toBeFalsy()
  })

  it('⭐⭐ 点「详情」⇒ 开的是本体详情抽屉, 载荷带着术语 id', async () => {
    renderWithApp(<OntologyView />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    // ⭐ 每一行都有一个「详情」⇒ 必须**限定到那一行**, 不能用 .first() 糊过去
    const row = screen.getByText('订单').closest('tr')
    expect(row, '术语行没渲染出来').toBeTruthy()
    // ⚠️ antd 会给**双汉字**按钮插空格 (仓库已知坑) ⇒ 用正则, 别用字面量
    fireEvent.click(within(row as HTMLElement).getByText(/详\s*情/))
    await waitFor(() => expect(useDrawerStore.getState().kind).toBe('ontology-detail'))
    expect(useDrawerStore.getState().payload.ontologyTermId).toBe('t1')
  })
})

describe('本体主画布 · 读权限', () => {
  it('⭐⭐⭐ 没有 ontology:read ⇒ 明说「没有权限」, 且**一个请求都不发**', async () => {
    useAuthStore.setState({ user: { ...adminUser(), permissions: ['task:read'] } })
    renderWithApp(<OntologyView />)
    await waitFor(() => expect(screen.getByTestId('ontology-no-permission')).toBeTruthy())
    expect(screen.getByText(/没有本体读取权限/)).toBeTruthy()
    expect(mockApi.getOntologyStatus).not.toHaveBeenCalled()
    expect(mockApi.listTerms).not.toHaveBeenCalled()
  })
})

describe('本体数据源 · 分区的 503 要原样显示', () => {
  it('⭐⭐⭐ AO 用户 id 没配 ⇒ 显示那句 503, **不说**「还没有分区」', async () => {
    mockApi.listZones.mockRejectedValue(
      new Error('本体服务的 AO 用户 id 未配置 —— 请在 backend/.env 配置 AO_USER_ID'),
    )
    renderWithApp(<OntologyDataSource />)
    // ⚠️ 限定在**分区那一块**: 同一页上还有连接/快照两张表, 它们各有自己的
    //   空态提示 ⇒ 不限定就会撞到 "Found multiple elements"。
    const zones = await screen.findByTestId('ontology-zones')
    await waitFor(() => expect(within(zones).getByTestId('fetch-notice')).toBeTruthy())
    expect(within(zones).getByText('取不到这份数据')).toBeTruthy()
    expect(within(zones).getByTestId('fetch-notice-detail').textContent).toContain('AO_USER_ID')
    expect(within(zones).queryByText('还没有分区。')).toBeFalsy()
  })

  it('⭐⭐ 真的没有分区 ⇒ 「还没有分区」照常出现', async () => {
    mockApi.listZones.mockResolvedValue([])
    renderWithApp(<OntologyDataSource />)
    const zones = await screen.findByTestId('ontology-zones')
    await waitFor(() => expect(within(zones).getByText('还没有分区。')).toBeTruthy())
  })
})
