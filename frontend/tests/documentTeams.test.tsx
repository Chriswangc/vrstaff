/**
 * ============================================================
 * documentTeams.test.tsx — 文档权限弹窗的**团队归属** (2026-10-31 批次 8-W)
 * ============================================================
 *
 * ⭐⭐ 8-W 实测到的缺陷 (两个, 都在"保存"这条路上):
 *
 *   ① 团队列表**取不到**被吞成**空下拉**
 *      listTeams() 打的是 /api/admin/teams —— 非 admin 拿到 403。
 *      此前是 `.catch(() => {})` ⇒ 下拉空着, 用户分不清
 *      "公司没有团队"与"我没权限看团队"。⇒ 界面把"取不到"说成"没有"。
 *
 *   ② 保存时**静默改写**文档归属
 *      表单初始化是 `setTeam(doc.team_id || 'team_default')` ——
 *      文档本来没有团队归属, 用户什么都没干, 保存时却把归属写成了
 *      'team_default'。而后端语义是: team_id **缺席 = 不改**, team_id='' = 400。
 *      ⇒ 前端替用户做了一个他没做的决定。
 *
 * ⭐ 8-W 的修法:
 *   · 团队列表失败 ⇒ 记下原因 + **禁用**下拉 + 显式提示("取不到", 不是"没有");
 *   · 表单缺省**不预选**任何团队;
 *   · 保存时用户没选 ⇒ **不传** team_id ⇒ 后端不动归属。
 *
 * ⭐⭐ 本文件守的是**效果**:
 *   · "403 时下拉不可用, 且界面上**说得清**为什么不可用";
 *   · "保存请求里**没有** team_id ⇒ 归属没被动过"(读真实调用参数, 不是读 state)。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { App as AntApp } from 'antd'

const mockAdminApi = vi.hoisted(() => ({
  listTeams: vi.fn(),
}))
const mockDocumentsApi = vi.hoisted(() => ({
  updateDocumentPermissions: vi.fn(),
  getDocuments: vi.fn(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
}))
vi.mock('../src/api/admin', () => mockAdminApi)
vi.mock('../src/api/documents', () => mockDocumentsApi)

import DocumentPermissionModal from '../src/components/DocumentPermissionModal'
import type { ImportedDocument } from '../src/api/documents'

function doc(over: Partial<ImportedDocument> = {}): ImportedDocument {
  const base = {
    id: 'doc_1',
    name: '员工手册.md',
    type: 'markdown',
    size: 1024,
    chunk_count: 1,
    entity_count: 0,
    relation_count: 0,
    status: 'ok',
    progress: 100,
    stage: '完成',
    created_at: '2026-10-31T09:00:00',
    is_public: 1,
    doc_status: 'published',
    security_level: 'public',
    read_deny_user: '',
  } satisfies ImportedDocument
  return { ...base, ...over }
}

function renderModal(d: ImportedDocument | null) {
  return render(
    <AntApp>
      <DocumentPermissionModal doc={d} open={!!d} onClose={() => undefined} />
    </AntApp>,
  )
}

/** antd 的 Select 渲染成一个 combobox; 选中值显示在 .ant-select-selection-item 里。 */
function selectEl(): HTMLElement {
  const el = document.querySelector('.ant-select')
  if (!el) throw new Error('页面上没有 Select')
  return el as HTMLElement
}

function selectedTeamText(): string {
  const el = document.querySelector('.ant-select-selection-item')
  return el?.textContent ?? ''
}

beforeEach(() => {
  mockAdminApi.listTeams.mockResolvedValue({
    teams: [
      { id: 'team_alpha', name: '研发组' },
      { id: 'team_beta', name: '财务组' },
    ],
  })
  mockDocumentsApi.updateDocumentPermissions.mockResolvedValue({ ok: true })
  vi.clearAllMocks()
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('D8 · 团队列表取不到 ≠ 没有团队 (8-W)', () => {
  it('⭐⭐⭐ 403 时下拉**不可用**, 且界面上说得出为什么', async () => {
    mockAdminApi.listTeams.mockRejectedValue(new Error('权限不足: 需要 admin'))

    renderModal(doc())

    await waitFor(() => {
      expect(
        screen.getByText(/取不到团队列表/),
        '403 被吞成空下拉 ⇒ 用户看到的是"没有团队", 而不是"我取不到"',
      ).toBeTruthy()
    })

    // 禁用: 一个"必然选不出结果"的控件继续可点, 用户只会反复试
    expect(
      selectEl().className,
      '取不到团队列表时下拉仍可点 ⇒ 用户反复试却永远选不出',
    ).toContain('ant-select-disabled')
  })

  it('⭐⭐ 403 时**不显示**"没有团队"这种话', async () => {
    mockAdminApi.listTeams.mockRejectedValue(new Error('权限不足: 需要 admin'))
    renderModal(doc())

    await waitFor(() => expect(screen.getByText(/取不到团队列表/)).toBeTruthy())
    expect(document.body.textContent).not.toContain('暂无团队')
  })

  it('⭐⭐ 列表正常时, 下拉可用且列出真实团队', async () => {
    renderModal(doc())

    await waitFor(() => expect(selectEl()).toBeTruthy())
    await waitFor(() => {
      expect(selectEl().className).not.toContain('ant-select-disabled')
    })
    expect(document.body.textContent).not.toContain('取不到团队列表')
  })
})

describe('D8 · 保存不许静默改写文档归属 (8-W)', () => {
  it('⭐⭐⭐ 文档**本来没有**团队归属 ⇒ 保存请求里不许出现 team_id', async () => {
    renderModal(doc()) // 夹具里没有 team_id

    await waitFor(() => expect(selectEl()).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }))

    await waitFor(() => {
      expect(mockDocumentsApi.updateDocumentPermissions).toHaveBeenCalled()
    })
    const [, patch] = mockDocumentsApi.updateDocumentPermissions.mock.calls[0]
    expect(
      patch,
      `保存请求里带了 team_id=${JSON.stringify(patch.team_id)} ⇒ 文档归属被静默改写`,
    ).not.toHaveProperty('team_id')
  })

  it('⭐⭐⭐ 预选不许是 team_default (文档没归属就显示"没归属")', async () => {
    renderModal(doc())

    await waitFor(() => expect(selectEl()).toBeTruthy())

    expect(
      selectedTeamText(),
      '表单把文档的归属预选成了默认团队 ⇒ 用户没选, 归属却被改了',
    ).not.toContain('team_default')
    expect(selectedTeamText(), '没有归属的文档不该显示任何团队').toBe('')
  })

  it('⭐⭐ 文档**已有**归属时, 保存请求里带上的是那个归属', async () => {
    renderModal(doc({ team_id: 'team_alpha' }))

    await waitFor(() => expect(selectEl()).toBeTruthy())
    await waitFor(() => {
      expect(selectedTeamText()).toContain('研发组')
    })

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }))

    await waitFor(() => {
      expect(mockDocumentsApi.updateDocumentPermissions).toHaveBeenCalled()
    })
    const [, patch] = mockDocumentsApi.updateDocumentPermissions.mock.calls[0]
    expect(patch.team_id).toBe('team_alpha')
  })

  it('⭐⭐⭐ 团队列表取不到 + 文档没归属 ⇒ 依然**不传** team_id', async () => {
    mockAdminApi.listTeams.mockRejectedValue(new Error('权限不足: 需要 admin'))
    renderModal(doc())

    await waitFor(() => expect(screen.getByText(/取不到团队列表/)).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }))

    await waitFor(() => {
      expect(mockDocumentsApi.updateDocumentPermissions).toHaveBeenCalled()
    })
    const [, patch] = mockDocumentsApi.updateDocumentPermissions.mock.calls[0]
    expect(patch, '取不到团队列表时不该顺手写一个归属').not.toHaveProperty('team_id')
  })
})
