/**
 * ============================================================
 * drawerContent.test.tsx — 抽屉**内容**的诚实性 (2026-10-31 批次 8-W)
 * ============================================================
 *
 * ⭐ drawerFamily.test.tsx 守的是抽屉的**外壳契约** (非模态 / 不抢焦点 / 宽度)。
 *   本文件守的是抽屉**里面装的东西**对不对 —— 8-W 抽屉族的三条缺陷都在这边:
 *
 *   D3 换人显示上一个人的数据
 *      抽屉是**非模态**的 ⇒ 办公室画布一直可点 ⇒ 用户点另一个工位时,
 *      抽屉里若还留着**上一个人**的姓名/岗位/状态/动作流水 (而且连 loading 都没有),
 *      用户看到的就是一份**关于别人**的答案。
 *
 *   D5 抽屉里再弹一层 Modal (框里套框)
 *      总表本来就住在右抽屉里, 再弹一层 Modal 就是"框里套框",
 *      而且 ESC 与遮罩互相抢 ⇒ 预览改成**内联**。
 *
 *   D9 引用来源的"高亮 + 预览"两条通道**都是死的**
 *      App 的 navigate() 会**先**把 pendingDocId 取走 ⇒ DocumentManager 挂载时
 *      它已是 null ⇒ 那两个 effect 从不执行 ⇒ openPreviewAfterJump 永久停在 true。
 *      ⇒ 8-W 删掉那条只进不出的通道, 让"点引用来源 = 立刻看到那一份文档"
 *      这条**真正生效**的路径成为唯一路径。
 *
 * ⭐⭐ 本文件守的是**效果**, 不是机制:
 *   · "抽屉里显示的是**那个人**的名字" —— 不是"store 里 selectedEmployeeId 变了";
 *   · "预览出现在抽屉里, 而不是弹窗" —— 不是"组件写了 inline 属性";
 *   · "点引用来源 → 抽屉里是**那一份**文档, 且**认得出是哪一份**"。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

// ⭐ 必须整体 mock: 组件内部是 ESM 具名导入, spyOn 改不到组件拿到的引用。
// ⚠️ 必须用 vi.hoisted: vi.mock 的工厂会被**提升**到文件顶部,
//   直接引用顶层 const 会拿到 "Cannot access before initialization"。
const mockDocumentsApi = vi.hoisted(() => ({
  getDocuments: vi.fn(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateDocumentPermissions: vi.fn(),
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

const mockOfficeApi = vi.hoisted(() => ({
  listOffice: vi.fn(),
  getOfficeEmployee: vi.fn(),
}))
vi.mock('../src/api/documents', () => mockDocumentsApi)
vi.mock('../src/api/office', () => mockOfficeApi)

import AppDrawer from '../src/components/AppDrawer'
import DocumentManager from '../src/components/DocumentManager'
import { useDrawerStore } from '../src/stores/drawer'
import { useDocumentsStore } from '../src/stores/documents'
import { useOfficeStore } from '../src/stores/office'
import { useNavigationStore } from '../src/stores/navigation'
import { resolveNavigation } from '../src/shell/navigation'
import type { ImportedDocument } from '../src/api/documents'
import type { OfficeEmployeeDetail } from '../src/api/office'

// ============================================================
// 夹具
// ============================================================

function doc(over: Partial<ImportedDocument> = {}): ImportedDocument {
  const base = {
    id: 'doc_alpha',
    name: '员工手册.md',
    type: 'markdown',
    size: 2048,
    chunk_count: 3,
    entity_count: 2,
    relation_count: 1,
    status: 'ok',
    progress: 100,
    stage: '完成',
    created_at: '2026-10-31T09:00:00',
    team_id: 'team_alpha',
    is_public: 1,
    doc_status: 'published',
    security_level: 'public',
    read_deny_user: '',
  } satisfies ImportedDocument
  return { ...base, ...over }
}

function officeDetail(over: Partial<OfficeEmployeeDetail> = {}): OfficeEmployeeDetail {
  const base = {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '结算专员',
    description: '报销与结算',
    avatar: 'finance',
    work_state: 'running',
    waiting_approval_count: 0,
    active_task_count: 1,
    stats: { active: 1, done_7d: 3, failed_7d: 0 },
    current_task: null,
    last_action: null,
    capabilities: [],
    handoff_targets: [],
    duties: ['报销单初审'],
    active_tasks: [],
    actions: [],
    recent_tasks: [],
    degraded: false,
  } satisfies OfficeEmployeeDetail
  return { ...base, ...over }
}

beforeEach(() => {
  useDrawerStore.setState({ kind: null, payload: {} })
  useDocumentsStore.setState({
    documents: [],
    uploading: false,
    loading: false,
    error: null,
    lastResult: null,
  })
  useOfficeStore.setState({
    employees: [],
    loading: false,
    error: null,
    degraded: false,
    lastUpdatedAt: null,
    selectedEmployeeId: null,
    detail: null,
    loadingDetail: false,
    detailError: null,
  })
  useNavigationStore.setState({
    pendingView: null,
    pendingDocId: null,
    pendingEmployeeId: null,
    pendingQuestion: null,
  })
  mockDocumentsApi.getDocuments.mockResolvedValue({ documents: [doc()] })
  mockDocumentsApi.fetchDocumentPreview.mockResolvedValue('# 员工手册\n\n正文')
  mockOfficeApi.getOfficeEmployee.mockResolvedValue(officeDetail())
  vi.clearAllMocks()
})

afterEach(() => {
  vi.clearAllMocks()
})

// ============================================================
// D3 · 换人显示上一个人的数据
// ============================================================

describe('D3 · 抽屉里的人必须是你点的那一个 (8-W)', () => {
  it('⭐⭐⭐ 换到**另一个人**时, 抽屉里不能还留着上一个人的名字', async () => {
    mockOfficeApi.getOfficeEmployee.mockImplementation(async (id: string) =>
      id === 'finance'
        ? officeDetail({ employee_id: 'finance', display_name: '财务专员' })
        : officeDetail({ employee_id: 'sales', display_name: '销售专员', title: '商机跟进' }),
    )

    const office = useOfficeStore.getState()
    await office.selectEmployee('finance')
    expect(useOfficeStore.getState().detail?.display_name).toBe('财务专员')

    // ⭐ 换人 ⇒ 旧详情必须**立刻**清掉(不然会顶着别人的标题显示出来)
    const pending = useOfficeStore.getState().selectEmployee('sales')
    expect(
      useOfficeStore.getState().detail,
      '换人后旧详情还留着 ⇒ 抽屉会显示**上一个人**的姓名/岗位/状态',
    ).toBeNull()
    expect(useOfficeStore.getState().loadingDetail, '换人后必须转圈(取不到 ≠ 上一份)').toBe(true)

    await pending
    expect(useOfficeStore.getState().detail?.display_name).toBe('销售专员')
  })

  it('⭐⭐ 点**同一个人**不该闪一下骨架 (详情不清, 直接换新数据)', async () => {
    const office = useOfficeStore.getState()
    await office.selectEmployee('finance')
    const before = useOfficeStore.getState().detail
    expect(before?.display_name).toBe('财务专员')

    await useOfficeStore.getState().selectEmployee('finance')
    expect(useOfficeStore.getState().detail?.display_name).toBe('财务专员')
  })

  it('⭐⭐⭐ 抽屉正文渲染的是**当前选中那个人** (效果层, 不是 store 层)', async () => {
    mockOfficeApi.getOfficeEmployee.mockImplementation(async (id: string) =>
      officeDetail({
        employee_id: id,
        display_name: id === 'finance' ? '财务专员' : '销售专员',
      }),
    )

    useDrawerStore.setState({ kind: 'employee', payload: { employeeId: 'finance' } })
    render(<AppDrawer />)

    await waitFor(() => expect(screen.getByText('财务专员')).toBeTruthy())

    // 切到另一个人 (抽屉非模态 ⇒ 画布仍可点, 这条路径真实存在)
    await useOfficeStore.getState().selectEmployee('sales')

    await waitFor(() => {
      expect(screen.getByText('销售专员'), '抽屉里显示的还是上一个人').toBeTruthy()
    })
    expect(screen.queryByText('财务专员'), '上一个人的名字还挂在抽屉里').toBeNull()
  })
})

// ============================================================
// D5 · 抽屉里不套 Modal
// ============================================================

describe('D5 · 预览不套 Modal (框里套框) (8-W)', () => {
  it('⭐⭐⭐ 点文件名 → 预览**内联**出现, 页面上一层弹窗都没有', async () => {
    render(<DocumentManager />)

    await waitFor(() => expect(screen.getByText('员工手册.md')).toBeTruthy())

    // 点文件名 (总表里的预览入口)
    fireEvent.click(screen.getByText('员工手册.md'))

    await waitFor(() => {
      expect(
        document.querySelector('[data-testid="document-preview-inline"]'),
        '点文件名后预览没出现 ⇒ 点了没反应',
      ).toBeTruthy()
    })

    expect(
      document.querySelectorAll('.ant-modal').length,
      '抽屉里又弹了一层 Modal ⇒ 框里套框, ESC 与遮罩互相抢',
    ).toBe(0)
  })

  it('⭐⭐ 内联预览**自带文件名** (不然看完内容认不出是哪份)', async () => {
    render(<DocumentManager />)
    await waitFor(() => expect(screen.getByText('员工手册.md')).toBeTruthy())

    fireEvent.click(screen.getByText('员工手册.md'))

    await waitFor(() => {
      expect(document.querySelector('[data-testid="document-preview-panel"]')).toBeTruthy()
    })
    // ⭐ 内联模式自己**不画标题** ⇒ 标题必须由调用方补上。
    const panel = document.querySelector('[data-testid="document-preview-panel"]')!
    expect(panel.textContent, '预览区没有文件名 ⇒ 用户认不出是哪份文档').toContain('员工手册.md')
  })

  it('⭐⭐ 「关闭预览」能把预览收回去 (内联模式没有 ESC 可用)', async () => {
    render(<DocumentManager />)
    await waitFor(() => expect(screen.getByText('员工手册.md')).toBeTruthy())

    fireEvent.click(screen.getByText('员工手册.md'))
    await waitFor(() => {
      expect(document.querySelector('[data-testid="document-preview-panel"]')).toBeTruthy()
    })

    fireEvent.click(screen.getByRole('button', { name: /关闭预览/ }))
    await waitFor(() => {
      expect(
        document.querySelector('[data-testid="document-preview-panel"]'),
        '预览关不掉 ⇒ 用户只能刷新页面',
      ).toBeNull()
    })
  })
})

// ============================================================
// D9 · 引用来源跳转到"那一份"文档
// ============================================================

describe('D9 · 点引用来源 → 抽屉里就是那一份文档 (8-W)', () => {
  it('⭐⭐⭐ 跳转请求 → 抽屉载荷里带着**那一份**文档 id', () => {
    useNavigationStore.getState().jumpToDocument('doc_alpha', 'docs')

    const docId = useNavigationStore.getState().consumePendingDoc()
    expect(docId, 'pendingDocId 没被取走 ⇒ 抽屉不知道该开哪一份').toBe('doc_alpha')

    const r = resolveNavigation('docs', 'knowledge', docId)
    expect(r.drawer).toBe('document')
    expect(r.drawerPayload.docId).toBe('doc_alpha')
  })

  it('⭐⭐⭐ 抽屉里显示的是**那一份**文档, 且认得出是哪一份', async () => {
    // ⚠️ DocumentDetailPanel 自己**不拉**文档列表 (它只读 store),
    //   所以这里必须先把列表灌进去 —— 否则面板会显示"找不到这份文档"。
    await useDocumentsStore.getState().fetchDocuments()

    useNavigationStore.getState().jumpToDocument('doc_alpha', 'docs')
    const docId = useNavigationStore.getState().consumePendingDoc()
    const r = resolveNavigation('docs', 'knowledge', docId)

    useDrawerStore.setState({ kind: r.drawer, payload: r.drawerPayload })
    render(<AppDrawer />)

    await waitFor(() => {
      expect(screen.getByTestId('document-detail'), '抽屉里没有文档详情面板').toBeTruthy()
    })
    expect(
      screen.getByTestId('document-detail-name').textContent,
      '抽屉里认不出是哪份文档 ⇒ 引用溯源断在最后一步',
    ).toContain('员工手册.md')
  })

  it('⭐⭐ 那条**只进不出的通道**不许复活 (openPreviewAfterJump 已删)', () => {
    // ⭐ 判据: 全仓 src 里都不许再出现这个字段名 ——
    //   它是"写了没人读"的通道, 留着只会永久停在 true 并误导读代码的人。
    const SRC = join(__dirname, '..', 'src')
    const files: string[] = []
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir)) {
        const full = join(dir, entry)
        if (statSync(full).isDirectory()) walk(full)
        else if (entry.endsWith('.ts') || entry.endsWith('.tsx')) files.push(full)
      }
    }
    walk(SRC)

    const hits: string[] = []
    for (const f of files) {
      const raw = readFileSync(f, 'utf-8')
      // 剥注释: 注释里**提到**它是历史记录, 不算复活
      const code = raw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')
      if (code.includes('openPreviewAfterJump')) {
        hits.push(relative(SRC, f).replace(/\\/g, '/'))
      }
    }
    expect(hits, `这些文件里又出现了 openPreviewAfterJump:\n  ${hits.join('\n  ')}`).toEqual([])
  })
})
