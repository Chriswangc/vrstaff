/**
 * ============================================================
 * shell/DocumentRailGroup.tsx — 左栏「文档」分组
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC §3.2)。
 *
 * ⭐ 文档的**读**在左栏, **管**在抽屉:
 *   左栏只列文档名 (点开 = 右抽屉预览 + 管理), 上传/权限/版本/删除都在抽屉里。
 *   以前是"一张 7 列表格独占一个页面", 现在文档降级成左栏里的一个列表项。
 *
 * ⭐ 「知识图谱」放在文档组末尾:
 *   图谱和文档是同一片知识的两面 (文档是**条目**, 图谱是**关系**),
 *   放一起符合心智模型; 而图谱是重可视化 ⇒ 用 70vw 宽抽屉, 不是窄抽屉。
 */

import { useEffect } from 'react'
import { Button, Empty } from 'antd'
import { ApartmentOutlined, FileTextOutlined, FolderOpenOutlined } from '@ant-design/icons'
import { RailItem } from './RailGroup'
import { useDocumentsStore } from '../stores/documents'
import { useDrawerStore } from '../stores/drawer'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from '../components/fetchState'
import FetchNotice from '../components/FetchNotice'
import type { ImportedDocument } from '../api/documents'

interface Props {
  collapsed: boolean
}

/** 文档状态 → 一眼可辨的短标签。取不到就是"取不到", 不显示成"正常"。 */
function statusText(d: ImportedDocument): string {
  if (d.status === 'processing') return d.progress != null ? `${d.progress}%` : '导入中'
  if (d.status === 'ok') return '就绪'
  if (d.status === 'partial') return '部分'
  if (d.status === 'error') return '失败'
  return ''
}

export default function DocumentRailGroup({ collapsed }: Props) {
  const documents = useDocumentsStore((s) => s.documents)
  const loading = useDocumentsStore((s) => s.loading)
  const documentsError = useDocumentsStore((s) => s.error)
  const fetchDocuments = useDocumentsStore((s) => s.fetchDocuments)
  const open = useDrawerStore((s) => s.open)

  // ⚠️ 只在**知识库模块挂载**时拉一次 —— 该分组不进虚拟员工模块,
  //   所以不会给那个模块平白加一份请求。
  useEffect(() => {
    void fetchDocuments()
  }, [fetchDocuments])

  // ⭐⭐ 批次 8-T: 「还没有导入文档」是一句**关于现实的断言** ——
  //   请求挂了时它是假的 (以前只有一句会消失的 toast, 列表照旧这么说)。
  //   ⇒ 失败时改成「取不到」。
  const documentsPhase = fetchPhase({
    loading,
    error: documentsError,
    count: documents.length,
  })

  if (collapsed) {
    return (
      <>
        <RailItem
          collapsed
          label="文档"
          icon={<FolderOpenOutlined />}
          onClick={() => open('document')}
          testId="rail-documents-collapsed"
        />
        <RailItem
          collapsed
          label="知识图谱"
          icon={<ApartmentOutlined />}
          onClick={() => open('graph')}
          testId="rail-graph-collapsed"
        />
      </>
    )
  }

  return (
    <>
      {documentsPhase === 'error' ? (
        <FetchNotice phase={documentsPhase} error={documentsError} compact />
      ) : documents.length === 0 ? (
        <Empty
          description={loading ? '加载中…' : '还没有导入文档'}
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          style={{ margin: '12px 0', color: 'var(--text-tertiary)' }}
        />
      ) : (
        documents.map((d) => (
          <RailItem
            key={d.id}
            label={d.name}
            icon={<FileTextOutlined />}
            tail={
              statusText(d) ? (
                <span className="rail-item-status" data-status={d.status}>
                  {statusText(d)}
                </span>
              ) : null
            }
            title={`${d.name}${statusText(d) ? ` · ${statusText(d)}` : ''}`}
            onClick={() => open('document', { docId: d.id })}
            testId={`rail-doc-${d.id}`}
          />
        ))
      )}

      {/* 文档管理总表 + 上传 */}
      <RailItem
        label="文档管理"
        icon={<FolderOpenOutlined />}
        onClick={() => open('document')}
        testId="rail-document-manager"
      />
      <RailItem
        label="知识图谱"
        icon={<ApartmentOutlined />}
        onClick={() => open('graph')}
        testId="rail-graph"
      />
    </>
  )
}

/** 供外部 (抽屉) 复用的"刷新文档列表"按钮 —— 抽屉里上传完要点它。 */
export function DocumentRefreshButton() {
  const fetchDocuments = useDocumentsStore((s) => s.fetchDocuments)
  return (
    <Button size="small" onClick={() => void fetchDocuments()}>
      刷新列表
    </Button>
  )
}
