/**
 * documentPreview.test.tsx — 文档原文件预览弹窗
 *
 * 锁定的契约:
 *   1. 存量文档 (后端 404) 必须展示**明确原因**, 不能空白或笼统"加载失败"
 *      —— 用户需要知道是自己文档的锅, 且知道要重新上传
 *   2. Markdown 要真的渲染出标题, 不是显示成纯文本
 *   3. PDF/DOCX 走 blob URL 而不是直接 src (iframe 带不了 Authorization header)
 *   4. ⭐ 关闭时必须 revokeObjectURL —— 否则反复预览持续泄漏内存
 *
 * ⚠️ 断言一律用 `document.querySelector` 而**不是** render 返回的 container:
 *   antd Modal 渲染到 portal (挂 document.body), 内容不在 container 子树里。
 *   用 container 查会得到 null, 而组件其实渲染得好好的 ——
 *   第一版就栽在这, 5 个用例全红, 现象与"功能坏了"一模一样。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import DocumentPreview from '../src/components/DocumentPreview'
import type { ImportedDocument } from '../src/api/documents'

// ⚠️ 必须用 vi.mock 整体替换模块, 不能用 vi.spyOn:
//   DocumentPreview 内部是 `import { fetchDocumentPreview } from '../api/documents'`,
//   ESM 的具名导入在**模块加载时**就绑定了。spyOn 改的是模块命名空间对象上的属性,
//   组件内部拿到的仍是原函数 —— 表现为"spy 装上了却毫无作用", mock 根本没进组件。
//   (第一版就是这么写的: 9 个用例里 6 个因为组件走了真实 fetch 而红。)
vi.mock('../src/api/documents', () => ({
  fetchDocumentFile: vi.fn(),
  fetchDocumentPreview: vi.fn(),
}))

// mock 之后再取, 拿到的是被替换后的实现
import { fetchDocumentFile, fetchDocumentPreview } from '../src/api/documents'

const mockFile = vi.mocked(fetchDocumentFile)
const mockPreview = vi.mocked(fetchDocumentPreview)

function makeDoc(over: Partial<ImportedDocument> = {}): ImportedDocument {
  return {
    id: 'doc_1',
    name: 'test.md',
    type: 'markdown',
    size: 1024,
    chunk_count: 1,
    entity_count: 0,
    relation_count: 0,
    status: 'ok',
    progress: 100,
    stage: '完成',
    created_at: new Date().toISOString(),
    ...over,
  }
}

/** jsdom 没有 createObjectURL/revokeObjectURL, 必须补上并可观测 */
let createdUrls: string[] = []
let revokedUrls: string[] = []

beforeEach(() => {
  createdUrls = []
  revokedUrls = []
  let seq = 0
  globalThis.URL.createObjectURL = vi.fn(() => {
    const u = `blob:mock/${++seq}`
    createdUrls.push(u)
    return u
  }) as any
  globalThis.URL.revokeObjectURL = vi.fn((u: string) => {
    revokedUrls.push(u)
  }) as any
  mockFile.mockReset()
  mockPreview.mockReset()
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('DocumentPreview · 存量文档如实提示', () => {
  it('⭐ 后端 404 时展示具体原因, 不是空白也不是笼统失败', async () => {
    mockPreview.mockRejectedValue(
      new Error('该文档为旧版本导入, 未保留原文件, 无法预览。请重新上传该文件。'),
    )
    render(<DocumentPreview doc={makeDoc({ name: '老文档.md' })} onClose={() => {}} />)

    // 必须出现"未保留原文件"和补救办法
    expect(await screen.findByText(/未保留原文件/)).toBeInTheDocument()
    expect(screen.getByText(/重新上传/)).toBeInTheDocument()
  })

  it('错误信息里含未保留原件的字样时才提示, 不做无脑兜底文案', async () => {
    mockPreview.mockRejectedValue(new Error('网络错误'))
    render(<DocumentPreview doc={makeDoc()} onClose={() => {}} />)
    // 后端给了什么就显示什么 —— 兜底会掩盖真实原因
    expect(await screen.findByText('网络错误')).toBeInTheDocument()
  })
})

describe('DocumentPreview · Markdown 渲染', () => {
  it('⭐ markdown 渲染出标题元素 (不是纯文本)', async () => {
    mockPreview.mockResolvedValue('# 一级标题\n\n正文段落')
    render(
      <DocumentPreview doc={makeDoc({ type: 'markdown' })} onClose={() => {}} />,
    )
    await waitFor(() => {
      expect(document.querySelector('h1')).toBeTruthy()
    })
    expect(document.querySelector('h1')?.textContent).toContain('一级标题')
  })

  it('text 类型走 <pre> 展示原文', async () => {
    mockPreview.mockResolvedValue('plain text body')
    render(
      <DocumentPreview doc={makeDoc({ type: 'text', name: 'a.txt' })} onClose={() => {}} />,
    )
    await waitFor(() => {
      expect(document.querySelector('pre')).toBeTruthy()
    })
    expect(document.querySelector('pre')?.textContent).toContain('plain text body')
  })
})

describe('DocumentPreview · blob URL 生命周期', () => {
  it('⭐ PDF 用 blob URL 而不是直接指向接口 URL', async () => {
    // ⚠️ 直接 <iframe src="/api/.../file"> 会 401 —— iframe 带不了
    //   Authorization header。必须 fetch 成 blob 再喂给 iframe。
    mockFile.mockResolvedValue(new Blob(['%PDF-1.4']))
    render(
      <DocumentPreview doc={makeDoc({ type: 'pdf', name: 'r.pdf' })} onClose={() => {}} />,
    )
    await waitFor(() => {
      const iframe = document.querySelector('iframe')
      expect(iframe).toBeTruthy()
      expect(iframe!.getAttribute('src')).toMatch(/^blob:/)
    })
    expect(mockFile).toHaveBeenCalled()
  })

  it('⭐ 关闭时 revoke 掉 blob URL (防内存泄漏)', async () => {
    mockFile.mockResolvedValue(new Blob(['%PDF-1.4']))
    const { rerender } = render(
      <DocumentPreview doc={makeDoc({ type: 'pdf', name: 'r.pdf' })} onClose={() => {}} />,
    )
    await waitFor(() => {
      expect(document.querySelector('iframe')).toBeTruthy()
    })
    expect(createdUrls.length).toBe(1)

    // 关闭 (doc 变 null)
    rerender(<DocumentPreview doc={null} onClose={() => {}} />)

    await waitFor(() => {
      expect(revokedUrls.length).toBe(1)
    })
    expect(revokedUrls[0]).toBe(createdUrls[0])
  })

  it('⭐ 连续预览多个文档, 每个旧的 blob URL 都被释放', async () => {
    mockFile.mockResolvedValue(new Blob(['%PDF-1.4']))
    const { rerender } = render(
      <DocumentPreview doc={makeDoc({ id: 'doc_1', type: 'pdf' })} onClose={() => {}} />,
    )
    await waitFor(() => expect(createdUrls.length).toBe(1))

    rerender(<DocumentPreview doc={makeDoc({ id: 'doc_2', type: 'pdf' })} onClose={() => {}} />)
    await waitFor(() => expect(createdUrls.length).toBe(2))

    // 换文档时上一份必须已释放 —— 否则查资料翻几篇文档就攒了一堆 Blob
    expect(revokedUrls).toContain(createdUrls[0])
  })

  it('docx 用 sandbox iframe 载入 (不直接 dangerouslySetInnerHTML)', async () => {
    mockPreview.mockResolvedValue('<h1>标题</h1>')
    render(
      <DocumentPreview doc={makeDoc({ type: 'docx', name: 'a.docx' })} onClose={() => {}} />,
    )
    await waitFor(() => {
      const iframe = document.querySelector('iframe')
      expect(iframe).toBeTruthy()
      // sandbox 是转义失效时的兜底防线
      expect(iframe!.getAttribute('sandbox')).toBe('')
      expect(iframe!.getAttribute('src')).toMatch(/^blob:/)
    })
  })
})

describe('DocumentPreview · 不展示态', () => {
  it('doc 为 null 时不渲染弹窗', () => {
    render(<DocumentPreview doc={null} onClose={() => {}} />)
    expect(document.querySelector('.ant-modal')).toBeFalsy()
    expect(mockPreview).not.toHaveBeenCalled()
  })
})
