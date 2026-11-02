/**
 * ============================================================
 * documentDetailStatus.test.tsx — 单文档详情面板的**状态呈现**
 * ============================================================
 *
 * ⭐ 守的是 2026-10-29 浏览器级回归抓到的真实缺陷:
 *   总表那一档的「状态」列会显示 error_msg, 而**单文档详情面板**只显示
 *   "MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系" —— 连"导入失败了"都没说。
 *   ⇒ 同一份失败文档, 两个入口给出两种说法; 详情这一处还把一次失败
 *     演成了"文档是空的"。用户既不知道失败了, 更不知道为什么。
 *
 * ⭐ 为什么这条守卫在**组件层**而不是只靠浏览器级:
 *   浏览器级用例(e2e/documents.spec.ts)要上传一份真文档、等它跑完导入
 *   流水线(20 秒起)才能构造出 status='error' 的夹具 —— 太贵。
 *   组件层可以直接摆一份失败文档, 于是这条契约**每次跑 vitest 都被验一次**。
 *
 * ⚠️ 断言一律用 document.querySelector 而不是 render 返回的 container:
 *   antd 的 Modal 渲染到 portal(挂在 document.body), 内容不在 container 子树里。
 *   (这条纪律来自 documentPreview.test.tsx 的同一篇教训。)
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { App as AntApp } from 'antd'
import DocumentDetailPanel from '../src/components/DocumentDetailPanel'
import { useDocumentsStore } from '../src/stores/documents'
import type { ImportedDocument } from '../src/api/documents'

/** ⚠️ 详情面板的「刷新」按钮会调它 —— 这里只需要一个不炸的替身。 */
vi.mock('../src/api/documents', async () => {
  const actual = await vi.importActual<typeof import('../src/api/documents')>(
    '../src/api/documents',
  )
  return {
    ...actual,
    getDocuments: vi.fn(async () => ({ documents: [] })),
  }
})

function makeDoc(over: Partial<ImportedDocument> = {}): ImportedDocument {
  return {
    id: 'doc_err',
    name: 'failed.md',
    type: 'markdown',
    size: 97,
    chunk_count: 0,
    entity_count: 0,
    relation_count: 0,
    status: 'error',
    progress: 20,
    stage: '失败',
    error_msg: '嵌入模型加载失败或超时, 已降级 (向量路将不可用)',
    created_at: new Date().toISOString(),
    ...over,
  }
}

function renderPanel(doc: ImportedDocument) {
  useDocumentsStore.setState({ documents: [doc], loading: false })
  return render(
    <AntApp>
      <DocumentDetailPanel docId={doc.id} />
    </AntApp>,
  )
}

beforeEach(() => {
  useDocumentsStore.setState({ documents: [], loading: false })
})

describe('单文档详情 · 状态呈现', () => {
  it('⭐ 导入失败的文档: 必须显示"失败"与失败原因', () => {
    const doc = makeDoc()
    renderPanel(doc)

    const err = document.querySelector('[data-testid="document-error"]')
    expect(err, '导入失败的文档, 详情面板没有渲染失败区块').toBeTruthy()
    expect(err!.textContent || '').toContain('导入失败')
    // ⭐ 原因必须**原样**呈现 —— 不是"加载失败"这种笼统说法
    expect(err!.textContent || '').toContain('嵌入模型加载失败或超时')
  })

  it('⭐ 失败原因缺失时也要说"失败"(不能整块消失)', () => {
    const doc = makeDoc({ error_msg: undefined })
    renderPanel(doc)

    const err = document.querySelector('[data-testid="document-error"]')
    expect(err, '没有 error_msg 就不显示失败 —— 用户只看到"0 块"').toBeTruthy()
    expect(err!.textContent || '').toContain('导入失败')
  })

  it('导入中的文档: 显示"导入中"而不是"失败"', () => {
    const doc = makeDoc({ status: 'processing', stage: '向量化 0/1 块', error_msg: undefined })
    renderPanel(doc)

    expect(
      document.querySelector('[data-testid="document-error"]'),
      '导入中的文档被渲染成了失败',
    ).toBeFalsy()
    expect(document.body.textContent || '').toContain('导入中')
  })

  it('成功档: 不渲染失败区块', () => {
    const doc = makeDoc({ status: 'ok', chunk_count: 3, stage: '完成', error_msg: undefined })
    renderPanel(doc)

    expect(document.querySelector('[data-testid="document-error"]')).toBeFalsy()
  })
})

// ============================================================
// 批次 8-R: 详情面板必须显示**文档名**
// ============================================================

describe('单文档详情 · 身份标识', () => {
  it('⭐⭐ 必须显示文档名(认不出是哪份文档, 溯源就断在最后一步)', () => {
    // ⭐ 缺陷背景 (2026-10-31 批次 8-R):
    //   面板此前**一个文件名都不显示** —— 只有
    //   "MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系",
    //   而抽屉标题又只是通用的「文档」。
    //   ⇒ 用户从对话里点一条**引用来源**跳过来, 落点是一串类型与计数,
    //     认不出是哪份文档 ⇒ 「引用溯源」断在最后一步。
    const doc = makeDoc({ name: '报销流程手册.md' })
    renderPanel(doc)

    const name = document.querySelector('[data-testid="document-detail-name"]')
    expect(name, '详情面板没有显示文档名 ⇒ 用户认不出是哪份文档').toBeTruthy()
    expect(name!.textContent || '', '显示的不是那份文档的名字').toContain('报销流程手册.md')
  })

  it('⭐ 文档名不许被元信息吞掉(它得是**看得见**的一行)', () => {
    const doc = makeDoc({ name: '差旅报销口径.md' })
    renderPanel(doc)

    const name = document.querySelector('[data-testid="document-detail-name"]')
    expect(name).toBeTruthy()
    // 判据落在**可见文本**上 —— 元素在 DOM 里但被样式藏掉, 同样是没显示
    expect(document.body.textContent || '').toContain('差旅报销口径.md')
  })
})
