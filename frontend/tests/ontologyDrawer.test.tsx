/**
 * ============================================================
 * ontologyDrawer.test.tsx — 本体详情抽屉的渲染级守卫
 * ============================================================
 *
 * ⭐ 守的是**用户会怎么读**:
 *   · 抽屉里真的有这个术语 (不是只有一个空标题)
 *   · 写入口按 `ontology:manage` 权限码开 —— 没有就不出现
 *   · **没有 synonyms 字段** (AO 不收 ⇒ 界面上摆一个存不下的输入框 = 骗人)
 *   · SQL 属性的「按术语筛选」是**前端**做的 ⇒ 只显示 term_id 对得上的那些
 *   · 取不到 ⇒ 说「取不到」, 不说「还没有列属性」
 *
 * ⭐ 抽屉正文走 `within(drawer)` 断言 —— 抽屉走 portal,
 *   `screen.getByText` 找不到"内容真的在这个抽屉里"这条性质。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, cleanup, waitFor, within } from '@testing-library/react'

const mockApi = vi.hoisted(() => ({
  getTerm: vi.fn(),
  listTermColumnAttributes: vi.fn(),
  listSqlAttributes: vi.fn(),
  getTermDetails: vi.fn(),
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

import AppDrawer from '../src/components/AppDrawer'
import { useDrawerStore } from '../src/stores/drawer'
import { useAuthStore, type UserInfo } from '../src/stores/auth'
import { useOfficeStore } from '../src/stores/office'
import { useNavigationStore } from '../src/stores/navigation'
import { DRAWER_LABELS } from '../src/views'

function user(permissions: string[]): UserInfo {
  return { id: 'u1', username: 'u1', roles: ['admin'], permissions }
}

beforeEach(() => {
  cleanup()
  vi.clearAllMocks()
  useDrawerStore.setState({ kind: 'ontology-detail', payload: { ontologyTermId: 't1' } })
  useOfficeStore.setState({
    employees: [],
    detail: null,
    loadingDetail: false,
    detailError: null,
    selectedEmployeeId: null,
  })
  useNavigationStore.setState({ pendingView: null, pendingEmployeeId: null })
  useAuthStore.setState({ user: user(['ontology:read', 'ontology:manage']) })
  mockApi.getTerm.mockResolvedValue({
    data: { term_id: 't1', name: '订单', description: '订单实体', name_certified: true },
  })
  mockApi.listTermColumnAttributes.mockResolvedValue({ data: [], count: 0 })
  mockApi.listSqlAttributes.mockResolvedValue({
    data: [
      { attribute_id: 'a1', name: '订单金额', expression: 'sum(amount)', term_id: 't1' },
      { attribute_id: 'a2', name: '客户等级', expression: 'level', term_id: 't2' },
    ],
  })
  mockApi.getTermDetails.mockResolvedValue({ data: { tables: [], tables_total: 0 } })
})

afterEach(() => {
  cleanup()
})

describe('本体详情抽屉 · 内容真的在抽屉里', () => {
  it('⭐⭐ 抽屉标题 = 注册表里的名字 (同一个目的地, 同一个名字)', async () => {
    render(<AppDrawer />)
    await waitFor(() => {
      const title = document.querySelector('.ant-drawer-title')
      expect(title?.textContent?.trim()).toBe(DRAWER_LABELS['ontology-detail'])
    })
  })

  it('⭐⭐ 抽屉里能看到这个术语的名字 (不是只有一个空标题)', async () => {
    render(<AppDrawer />)
    const drawer = screen.getByTestId('app-drawer-ontology-detail')
    await waitFor(() => expect(within(drawer).getByText('订单')).toBeTruthy())
  })

  it('⭐⭐ 全页面只有**一个**抽屉 (没有嵌套抽屉)', async () => {
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    expect(document.querySelectorAll('.ant-drawer').length).toBe(1)
  })
})

describe('本体详情抽屉 · 写权限', () => {
  it('⭐⭐⭐ 没有 ontology:manage ⇒ **不出现**任何写入口', async () => {
    useAuthStore.setState({ user: user(['ontology:read']) })
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    expect(screen.queryByText('保存术语')).toBeFalsy()
    expect(screen.queryByText('新建 SQL 属性')).toBeFalsy()
    // ⚠️ antd 会给**双汉字**按钮插空格 (仓库已知坑) ⇒ 用正则, 别用字面量
    expect(screen.queryByText(/删\s*除/)).toBeFalsy()
  })

  it('⭐⭐ 有 ontology:manage ⇒ 写入口出现', async () => {
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    expect(screen.getByText('保存术语')).toBeTruthy()
    expect(screen.getByText('新建 SQL 属性')).toBeTruthy()
  })
})

describe('本体详情抽屉 · 术语编辑区', () => {
  it('⭐⭐⭐ 术语编辑区**没有 synonyms 字段** (AO 不收 ⇒ 摆出来就是骗人)', async () => {
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    // 界面上不许出现任何「同义/别名」输入框
    expect(screen.queryByPlaceholderText(/同义/)).toBeFalsy()
    expect(screen.queryByPlaceholderText(/别名/)).toBeFalsy()
    expect(screen.queryByText(/synonym/i)).toBeFalsy()
  })

  it('⭐⭐ 编辑区里能看到的字段只有 AO 接受的那几项', async () => {
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    expect(screen.getByPlaceholderText('术语名')).toBeTruthy()
    expect(screen.getByPlaceholderText('术语描述')).toBeTruthy()
    expect(screen.getByPlaceholderText('负责人 owner_id')).toBeTruthy()
    expect(screen.getByText('名称已认证')).toBeTruthy()
    expect(screen.getByText('描述已认证')).toBeTruthy()
  })
})

describe('本体详情抽屉 · SQL 属性按术语筛选 (前端做)', () => {
  it('⭐⭐⭐ 只显示 term_id 对得上的那些 (AO 的列表端点没有术语过滤参数)', async () => {
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单金额')).toBeTruthy())
    expect(screen.queryByText('客户等级')).toBeFalsy()
  })

  it('⭐⭐ 口径说明写在界面上 (不许让用户以为这是服务端的筛选)', async () => {
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单金额')).toBeTruthy())
    expect(screen.getByText(/AO 的列表端点没有术语过滤参数/)).toBeTruthy()
  })
})

describe('本体详情抽屉 · 取不到', () => {
  it('⭐⭐⭐ 术语取不到 ⇒ 说「取不到」, **不说**「还没有列属性」', async () => {
    mockApi.getTerm.mockRejectedValue(new Error('本体服务未配置'))
    mockApi.listTermColumnAttributes.mockRejectedValue(new Error('本体服务未配置'))
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByTestId('fetch-notice')).toBeTruthy())
    expect(screen.getByText('取不到这份数据')).toBeTruthy()
    expect(screen.queryByText('这个术语下还没有列属性。')).toBeFalsy()
  })

  it('⭐⭐⭐ 一块子数据取不到 ⇒ **不许**把整张抽屉打成错误态 (术语名照样在)', async () => {
    // ⭐ 这条是 2026-12-11 浏览器级 e2e 撞出来的真缺陷: 原来用 Promise.all ——
    //   AO 没配时 `sql-attributes` 是 503 ⇒ 整个抽屉变错误态, 连已取到的术语名都没了。
    //   把「SQL 属性取不到」演成了「这个术语打不开」。
    mockApi.listSqlAttributes.mockRejectedValue(new Error('本体服务未配置'))
    render(<AppDrawer />)
    await waitFor(() => expect(screen.getByText('订单')).toBeTruthy())
    // 术语本体照样在
    expect(screen.getByPlaceholderText('术语名')).toBeTruthy()
    // 挂的那一块自己说「取不到」, 且**不许**说成「还没有 SQL 属性」
    expect(screen.getByText('取不到这份数据')).toBeTruthy()
    expect(screen.queryByText('这个术语下还没有 SQL 属性。')).toBeFalsy()
  })
})
