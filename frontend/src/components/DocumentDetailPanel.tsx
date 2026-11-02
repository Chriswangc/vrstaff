/**
 * ============================================================
 * DocumentDetailPanel.tsx — 单文档详情 (抽屉内的内容)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑。左栏点某份文档 → 右抽屉展开它的预览与管理。
 *
 * ⭐ 预览用**内联模式**的 DocumentPreview (不套 Modal):
 *   抽屉里再弹一层 Modal 会变成"框里套框", 而且 ESC 与遮罩互相抢。
 *
 * ⭐ 动作只有两个: 编辑权限 / 删除。
 *   其余 (上传新文档、批量管理) 在抽屉的"文档管理"总表那一档里。
 */

import { useMemo, useState } from 'react'
import { Button, Empty, Space } from 'antd'
import { DeleteOutlined, EditOutlined } from '@ant-design/icons'
import DocumentPreview from './DocumentPreview'
import DocumentPermissionModal from './DocumentPermissionModal'
import { useDeleteDocument } from './documentActions'
import { useDocumentsStore } from '../stores/documents'
import type { ImportedDocument } from '../api/documents'

export default function DocumentDetailPanel({ docId }: { docId: string }) {
  const documents = useDocumentsStore((s) => s.documents)
  const loading = useDocumentsStore((s) => s.loading)
  const fetchDocuments = useDocumentsStore((s) => s.fetchDocuments)
  const deleteDocument = useDeleteDocument()
  const [permDoc, setPermDoc] = useState<ImportedDocument | null>(null)

  const doc = useMemo(() => documents.find((d) => d.id === docId) ?? null, [documents, docId])

  if (!doc) {
    return (
      <Empty
        description={loading ? '加载中…' : '找不到这份文档 —— 可能已被删除，或你没有访问权限'}
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        style={{ padding: '32px 0' }}
      />
    )
  }

  const canPreview = doc.status === 'ok' || doc.status === 'partial'

  return (
    <div className="docdetail-col docdetail-col--d-flex-fd-col-g-space-4" data-testid="document-detail">
      {/* ---------- 文档名 (2026-10-31 批次 8-R) ---------- */}
      {/* ⭐⭐ 此前这个面板**一个文件名都不显示** —— 只有
          "MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系"。
          ⇒ 用户从对话里点一条引用来源跳过来, 落点显示的是一串类型与计数,
            抽屉标题又只是通用的「文档」⇒ **认不出是哪份文档**。
          ⇒ 「引用溯源」断在最后一步: 追到了文档, 却追不出是哪一份。
          ⇒ 文件名是这份文档在界面上**唯一**的身份标识, 必须摆出来。 */}
      <div
        className="docdetail-name docdetail-name--fs-md-c-primary"
        data-testid="document-detail-name"
      >
        {doc.name}
      </div>
      {/* ---------- 元信息 + 动作 ---------- */}
      <div className="docdetail-col-g docdetail-col-g--d-flex-fd-col-g-8">
        <div className="docdetail-text docdetail-text--fs-sm-c-secondary">
          {doc.type.toUpperCase()} · {(doc.size / 1024).toFixed(0)} KB · {doc.chunk_count} 块 ·{' '}
          {doc.entity_count} 实体 · {doc.relation_count} 关系
        </div>
        <Space size={8}>
          <Button
            size="small"
            icon={<EditOutlined />}
            onClick={() => setPermDoc(doc)}
            data-testid="document-edit-permission"
          >
            编辑权限
          </Button>
          <Button
            size="small"
            danger
            icon={<DeleteOutlined />}
            disabled={doc.status === 'processing'}
            onClick={() => deleteDocument(doc)}
            data-testid="document-delete"
          >
            删除
          </Button>
          <Button size="small" onClick={() => void fetchDocuments()}>
            刷新
          </Button>
        </Space>
      </div>

      {/* ---------- 预览 ---------- */}
      {doc.status === 'processing' && (
        <Empty
          description="文档正在导入中，完成后可预览原文件"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          style={{ padding: '24px 0' }}
        />
      )}
      {/*
        ⭐⭐ 导入失败必须在这里**说出来**(2026-10-29 浏览器级回归抓到的真实缺陷):
          总表那一档的「状态」列会显示 error_msg, 而详情面板原本只显示
          "0 块 · 0 实体 · 0 关系" —— 于是同一份失败文档, 两个入口给出两种说法,
          而详情这一处连"失败了"都没说 ⇒ 用户以为文档是空的。
          守它的浏览器级用例: e2e/documents.spec.ts
          「详情面板的状态呈现必须与后端一致(失败要说出原因)」
      */}
      {doc.status === 'error' && (
        <div
          className="docdetail-col--d-flex-fd-col-g-space-4"
          data-testid="document-error"
        >
          <div className="doc-text--fs-sm-c-danger">导入失败</div>
          <div className="docdetail-text--fs-sm-c-secondary">
            {doc.error_msg || '未知错误'}
          </div>
        </div>
      )}
      {canPreview && <DocumentPreview doc={doc} inline />}

      <DocumentPermissionModal
        doc={permDoc}
        open={!!permDoc}
        onClose={() => setPermDoc(null)}
        onSaved={() => void fetchDocuments()}
      />
    </div>
  )
}
