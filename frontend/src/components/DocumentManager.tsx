/**
 * DocumentManager.tsx — 知识库文档管理页（Linear 风格重构）
 *
 * - 上传区：极简虚线框 + 文字，不用 AntD Dragger 云朵图标
 * - 状态标签：浅灰底色，不用彩色 Tag
 * - 进度条：纯色骨架，不用渐变；阶段文字 12px 灰色
 * - 加载状态：表格行骨架，不用 Spin 旋转
 * - 删除 ⏳ emoji 改为纯文字提示
 */

import { useEffect, useRef, useState } from 'react'
import { Button, Space, Table, Upload, App as AntApp, Tag } from 'antd'
import {
  InboxOutlined,
  DeleteOutlined,
  EditOutlined,
  FileTextOutlined,
  FilePdfOutlined,
  FileMarkdownOutlined,
} from '@ant-design/icons'
import type { UploadProps } from 'antd'
import { useDocumentsStore } from '../stores/documents'
import type { ImportedDocument } from '../api/documents'
import DocumentPreview from './DocumentPreview'
import DocumentPermissionModal from './DocumentPermissionModal'
import { useDeleteDocument } from './documentActions'
import DemoBadge from './DemoBadge'
import SemanticTag from './SemanticTag'
import { docStatusTone } from '../theme/semantic'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import { cssVars } from '../theme/cssVars'

/**
 * ⭐ 摘要条 (2026-10-29 双模块 IA 重塑时从 KnowledgeBasePage 搬进来):
 *   文档管理不再是"独占一个页面", 而是右抽屉里的一档 ⇒ 它的摘要条也跟着搬。
 *
 * ⚠️ 这三项是**演示档** (后端无文件夹分组/版本/索引状态端点) ⇒ 必须挂 DemoBadge。
 * ⚠️ 检索索引只吃 faqs.json (AGENTS.md: 只改 policies 无效, 改完要
 *   ./start.sh seed 重建索引) —— 摘要条里如实写这一句, 别让人白改。
 *
 * ⭐⭐ 2026-10-30 批次 8-P: 原来这里有一个「文件夹权限分组」下拉
 *   (IT 支持组 · 78 份 / 人力组 · 24 份 / 财务组 · 19 份),
 *   但表格的 dataSource **不按它过滤** ⇒ 选了等于没选,
 *   而且那三个份数是**写死的**(后端没有分组、没有份数这个概念)。
 *   ⇒ 下拉与写死份数**一起删掉**, 换成一句如实说明:
 *     "后端暂无分组能力, 暂不过滤"。
 *   ⇒ 界面不许许诺做不到的事 —— 一个选了不起作用的筛选器比没有更糟
 *     (用户会以为自己在缩小范围, 于是漏看文档)。
 */

const { Dragger } = Upload

function typeTag(type: string) {
  const map: Record<string, { color: string; icon: React.ReactNode }> = {
    pdf: { color: 'var(--danger)', icon: <FilePdfOutlined /> },
    docx: { color: 'var(--info)', icon: <FileTextOutlined /> },
    markdown: { color: 'var(--brand)', icon: <FileMarkdownOutlined /> },
    text: { color: 'var(--text-tertiary)', icon: <FileTextOutlined /> },
  }
  return map[type] || { color: 'var(--text-tertiary)', icon: <FileTextOutlined /> }
}

export default function DocumentManager() {
  const store = useDocumentsStore()
  const { message, modal } = AntApp.useApp()
  const { documents, uploading, loading, error, lastResult } = store

  // 文档权限编辑 —— 弹窗本体抽到 DocumentPermissionModal (表格与单文档详情共用)
  const [permDoc, setPermDoc] = useState<ImportedDocument | null>(null)
  const deleteDocument = useDeleteDocument()

  // ============================================================
  // 原文件预览 (8-W: 内联, 不套 Modal —— 见下方注释)
  // ============================================================
  // ⭐⭐⭐ 8-W: 此前这里有**两套**"跳到某一份文档"的机制, 而**两套都是死的**:
  //   ① 高亮定位: 读 pendingDocId → setHighlightId → 滚动 + 高亮那一行;
  //   ② 预览通道: 读 openPreviewAfterJump → 直接打开预览弹窗。
  //   死因: App 的 navigate() 会**先**把 pendingDocId 取走 (它要靠这个 id
  //   决定抽屉开"总表"还是"某一份文档"), 于是本组件挂载时 pendingDocId
  //   已经是 null ⇒ 两个 effect **从不执行**。
  //   ⇒ 8-W 删掉这两套残留。真正生效的路径只有一条:
  //     pendingDocId → App → drawerPayload.docId → DocumentDetailPanel(内联预览)
  //   即"点引用来源 = 直接看到那一份文档", 不必先落到总表再自己找。
  const [previewDoc, setPreviewDoc] = useState<ImportedDocument | null>(null)

  /** 导入中的文档不提供预览: 原件虽已落盘, 但用户会以为预览的是完整导入结果 */
  const canPreview = (d: ImportedDocument) => d.status === 'ok' || d.status === 'partial'

  const openPreview = (doc: ImportedDocument) => {
    if (doc.status === 'processing') {
      message.info('文档正在导入中，请等待完成后再预览')
      return
    }
    setPreviewDoc(doc)
  }

  // ⭐ 预览打开后滚到它那儿 —— 总表可能很长, 预览区在顶部,
  //   用户点了靠下的一行却看不到内容, 会以为"点了没反应"。
  // ⚠️⚠️ scrollIntoView 要**两层**可选链: 可选链是"链"不是"伞" ——
  //   `ref.current?.scrollIntoView(...)` 只护住了 ref 为空,
  //   而 jsdom / 老浏览器里 scrollIntoView 这个**方法本身**可能不存在
  //   ⇒ 那时整块抛错, 预览区**根本渲染不出来**(8-W 单测实测)。
  const previewRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    if (!previewDoc) return
    previewRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
  }, [previewDoc])

  const openPermModal = (doc: ImportedDocument) => {
    setPermDoc(doc)
  }

  useEffect(() => {
    store.fetchDocuments().then(() => {
      if (store.documents.some((d) => d.status === 'processing')) {
        store.startPolling()
      }
    })
    return () => store.stopPolling()
  }, [])

  useEffect(() => {
    if (lastResult?.started) {
      message.info(`「${lastResult.name}」已开始后台导入，进度见列表`)
    }
    if (lastResult?.completed) {
      message.success('文档导入完成，可切换到图谱页查看新增节点')
    }
  }, [lastResult])

  useEffect(() => {
    if (error) message.error(error)
  }, [error])

  // ⭐ 批次 8-T: 「没有文档」与「文档取不到」是两件事。
  const documentPhase = fetchPhase({ loading, error, count: documents.length })

  const handleUpload = async (file: File) => {
    try {
      await store.upload(file)
    } catch {
      // 错误由 store.error + useEffect 展示
    }
    return false
  }

  const handleDelete = (record: ImportedDocument) => {
    deleteDocument(record)
  }

  const renderStatus = (record: any) => {
    // 文案本地维护; 颜色统一走 semantic.ts 的 DOC_STATUS_TONES
    // (原来是 antd 状态预设名, 与 Dashboard 的文档状态色各一套)
    const map: Record<string, string> = {
      processing: '导入中',
      ok: '完成',
      partial: '部分成功',
      error: '失败',
    }
    const label = map[record.status] ?? record.status
    // ⭐ 2026-11-19 批次 UX-v4 (PRD F-06): 进度条那一列被收进**状态列**
    //   ⇒ 导入中的百分比必须在这里说出来, 否则"正在导入"只剩一个标签。
    const suffix =
      record.status === 'processing' && record.progress != null ? ` ${record.progress}%` : ''
    return (
      <SemanticTag tone={docStatusTone(record.status)}>
        {label}
        {suffix}
      </SemanticTag>
    )
  }

  /**
   * ⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-06): 文档表格的**列按优先级收口**。
   *
   * 此前这张表有 7 列 (文件名 / 类型 / 大小 / 导入进度 / 状态 / 导入时间 / 操作),
   * 而它**只**出现在 560px 宽的抽屉里 ⇒ 固定列宽合计 740px > 可用宽度
   * ⇒ 「文件名」表头被压成「文/件/名」**三行单字**(设计实测)。
   *
   * ⇒ 现在按 PRD 的优先级分配:
   *   · **文件名** —— 占剩余宽度 (第一列, 固定布局下自动补齐), 超长文本 ellipsis;
   *   · **状态**   —— 固定 92px (导入中的百分比也在这里);
   *   · **操作**   —— 固定 88px (两个图标钮);
   *   · 其余 (类型 / 大小 / 导入时间 / 失败原因) 收进**文件名那一列的第二行**
   *     与 title 属性 ⇒ 信息不丢, 只是不再各占一列。
   */
  const columns = [
    {
      title: '文件名',
      dataIndex: 'name',
      key: 'name',
      // ⭐ 固定表格布局 + ellipsis: 列宽由列定义决定, 长文件名省略而不是换行。
      ellipsis: true,
      render: (name: string, record: any) => {
        const t = typeTag(record.type)
        const clickable = canPreview(record)
        const meta = [
          record.type ? record.type.toUpperCase() : '',
          typeof record.size === 'number' ? `${(record.size / 1024).toFixed(0)} KB` : '',
          record.status === 'error' ? (record.error_msg || '未知错误').slice(0, 60) : '',
        ]
          .filter(Boolean)
          .join(' · ')
        // ⭐ 完整信息进 title ⇒ 省略号不会让信息**静默**丢失 (F-10-b 同款纪律)
        const fullTitle = [
          name,
          meta,
          record.created_at ? new Date(record.created_at).toLocaleString('zh-CN', { hour12: false }) : '',
        ]
          .filter(Boolean)
          .join(' · ')
        return (
          <div className="doc-name-cell">
            <div className="doc-name-cell-head">
              <span className="doc-name-cell-icon fe-color" style={cssVars({ '--fe-color': t.color })}>
                {t.icon}
              </span>
              {/* ⭐ 文件名本身是预览入口。
                  role="button" 必须同时配 tabIndex + 键盘处理,
                  否则 Tab 能选中却按 Enter 没反应 —— 那是假按钮。 */}
              <span
                role={clickable ? 'button' : undefined}
                tabIndex={clickable ? 0 : undefined}
                onClick={clickable ? () => openPreview(record) : undefined}
                onKeyDown={
                  clickable
                    ? (e: React.KeyboardEvent) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          openPreview(record)
                        }
                      }
                    : undefined
                }
                title={fullTitle}
                className="doc-name-cell-text doc-text-fw doc-text-fw--fw-500 fe-color fe-cursor"
                style={cssVars({ '--fe-cursor': clickable ? 'pointer' : 'default', '--fe-color': clickable ? 'var(--brand)' : undefined })}
              >
                {name}
              </span>
            </div>
            {meta && <div className="doc-name-cell-meta">{meta}</div>}
          </div>
        )
      },
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 92,
      render: (_: any, record: any) => renderStatus(record),
    },
    {
      title: '操作',
      key: 'action',
      width: 88,
      render: (_: any, record: any) => (
        <Space size="small">
          <Button
            type="text"
            icon={<EditOutlined />}
            title="编辑权限"
            onClick={() => openPermModal(record)}
          />
          <Button
            type="text"
            danger
            disabled={record.status === 'processing'}
            icon={<DeleteOutlined />}
            title="删除"
            onClick={() => handleDelete(record)}
          />
        </Space>
      ),
    },
  ]

  const anyProcessing = documents.some((d) => d.status === 'processing')

  return (
    <div style={styles.container}>
      <div style={styles.inner}>
        <h2 style={styles.title}>知识库文档管理</h2>
        <p style={styles.subtitle}>
          上传 PDF / Word / Markdown 文档，后台自动完成：解析 → 分块向量化（可被对话检索）→ LLM 实体抽取（写入图谱）。
        </p>

        {/* 摘要条: 权限分组 / 版本 / Milvus 索引状态 (演示档) */}
        <div
          data-testid="kb-meta-strip"
          className="doc-block doc-block--d-flex-ai-center-g-space-4-fw2-wrap-p-10px-12px--bokee4"
        >
          <span className="doc-row doc-row--d-inline-flex-ai-center-g-8">
            <span className="doc-text-fs doc-text-fs--fs-xs-c-secondary-fw-600">
              文件夹权限分组
            </span>
            <DemoBadge />
            {/* ⭐ 8-P: 下拉已删 —— 表格本来就不按分组过滤, 留一个选了不起作用的
                筛选器只会让人以为自己在缩小范围(于是漏看文档)。 */}
            <span className="doc-text-fs-2 doc-text-fs-2--fs-xs-c-muted">
              后端暂无分组能力, 暂不过滤
            </span>
          </span>

          <span className="doc-row doc-row--d-inline-flex-ai-center-g-8">
            <span className="doc-text-fs doc-text-fs--fs-xs-c-secondary-fw-600">文档版本</span>
            <Tag className="fe-tag-flush">v2 · 全量快照</Tag>
          </span>

          <span className="doc-row doc-row--d-inline-flex-ai-center-g-8">
            <span className="doc-text-fs doc-text-fs--fs-xs-c-secondary-fw-600">Milvus 索引</span>
            <Tag className="fe-tag-flush">faqs 集合 · 已建索引</Tag>
          </span>

          <span className="doc-text-fs-2 doc-text-fs-2--fs-xs-c-muted">
            检索索引只吃 faqs.json —— 改 policies 不进召回, 改完需 ./start.sh seed 重建
          </span>
        </div>

        <Dragger
          accept=".pdf,.docx,.md,.markdown,.txt"
          showUploadList={false}
          multiple={false}
          disabled={uploading}
          beforeUpload={handleUpload}
          style={styles.dragger}
        >
          <div style={styles.dropZoneContent}>
            <div style={styles.dropIcon}>
              <InboxOutlined />
            </div>
            <p style={styles.dropText}>
              {uploading ? '正在上传文件...' : '点击或拖拽文件到此处上传'}
            </p>
            <p style={styles.dropHint}>
              支持 PDF / DOCX / MD / TXT，单文件 ≤ 20MB；同名重复上传自动替换
            </p>
          </div>
        </Dragger>

        {/* ⭐⭐ 8-W: 预览**内联**, 不套 Modal ——
            这张总表本身就在**右侧抽屉**里 (AppDrawer 的 document 档),
            再弹一层 Modal 就是"框里套框", 而且 ESC / 遮罩互相抢。
            ⇒ 与 DocumentDetailPanel 用**同一种**内联模式 (规则只写一处)。
            ⚠️ 内联模式**自己不显示文件名** ⇒ 这里补一行标题,
            否则用户看完内容还是认不出是哪份文档 (8-R 同一个病根)。 */}
        {previewDoc && (
          <div
            className="doc-block doc-block--mb-16"
            ref={previewRef}
            data-testid="document-preview-panel"
          >
            <div className="doc-row doc-row--d-flex-ai-center-jc-space-between-mb-8">
              <span className="doc-text-fw doc-text-fw--fw-500">{previewDoc.name}</span>
              <Button size="small" onClick={() => setPreviewDoc(null)}>
                关闭预览
              </Button>
            </div>
            <DocumentPreview doc={previewDoc} inline />
          </div>
        )}

        <Table
          columns={columns}
          dataSource={documents}
          rowKey="id"
          /* ⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-06): 固定表格布局 ——
             列宽由列定义决定(第一列补齐剩余宽度), 不受内容长度牵着走
             ⇒ 表头不会被内容压成「文/件/名」三行单字。 */
          tableLayout="fixed"
          loading={loading && documents.length === 0 ? {
            indicator: <SpinSkeleton />,
            spinning: true,
          } : false}
          size="small"
          pagination={false}
          // ⭐⭐ 批次 8-T: 「暂无导入文档」是一句**关于现实的断言** ——
          //   取不到文档时它是假的 (以前只有一句会消失的 toast, 表里照旧这么说)。
          //   ⇒ 失败时改成「取不到」。
          locale={{
            emptyText: (
              <FetchNotice
                phase={documentPhase}
                error={error}
                emptyText="暂无导入文档"
                onRetry={() => void store.fetchDocuments()}
              />
            ),
          }}
          rowClassName="doc-table-row"
          // ⭐ data-doc-row-id: **真实行**的语义锚点。antd Table 会把它透传到
          //   渲染出的 <tr> —— e2e 用它数"这份列表里真的有几行"
          //   (不能数 .ant-table-tbody tr: 空表也会渲染一行 placeholder)。
          //   ⚠️ 8-W: 它**不再**是"跳转高亮"的锚点了 —— 那套机制随
          //   pendingDocId 一起被 App 抢先消费, 从来没生效过 ⇒ 已删。
          onRow={(record) => ({
            'data-doc-row-id': record.id,
          } as React.HTMLAttributes<HTMLTableRowElement>)}
        />

        {anyProcessing && (
          <div style={styles.processingTip}>
            后台导入进行中，此页面可离开，完成后列表自动更新
          </div>
        )}
      </div>

      {/* 文档权限编辑 (共享组件: 总表与单文档详情共用同一实现, 避免两处漂移) */}
      {/* ⭐ 权限弹窗**保留模态**: 它要用户**做决定**(改密级/改归属), 模态是对的。
          与"预览"不同 —— 预览是"看一眼", 不该打断当前上下文。 */}
      <DocumentPermissionModal
        doc={permDoc}
        open={!!permDoc}
        onClose={() => setPermDoc(null)}
        onSaved={() => void store.fetchDocuments()}
      />
    </div>
  )
}

/* 骨架 loading（代替 AntD Spin 旋转图标） */
function SpinSkeleton() {
  return <div className="skeleton skeleton--w-60-h-16-br-4" />
}

const styles: Record<string, React.CSSProperties> = {
  container: {
    padding: 'var(--space-6)',
    height: '100%',
    overflowY: 'auto',
  },
  inner: {
    maxWidth: 1100,
    margin: '0 auto',
  },
  title: {
    fontSize: 'var(--text-xl)',
    fontWeight: 600,
    marginBottom: 'var(--space-1)',
  },
  subtitle: {
    color: 'var(--text-tertiary)',
    fontSize: 'var(--text-sm)',
    marginBottom: 'var(--space-5)',
    lineHeight: 1.6,
  },
  dragger: {
    background: 'var(--bg-canvas)',
    border: '1px dashed var(--border-strong)',
    borderRadius: 'var(--radius-lg)',
    marginBottom: 'var(--space-6)',
    padding: 'var(--space-8) var(--space-6)',
  },
  dropZoneContent: {
    textAlign: 'center',
  },
  dropIcon: {
    fontSize: 36,
    color: 'var(--text-tertiary)',
    marginBottom: 'var(--space-2)',
  },
  dropText: {
    fontSize: 'var(--text-md)',
    color: 'var(--text-primary)',
    marginBottom: 'var(--space-1)',
  },
  dropHint: {
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
  },
  processingTip: {
    marginTop: 'var(--space-3)',
    fontSize: 'var(--text-sm)',
    color: 'var(--text-secondary)',
    textAlign: 'center',
  },
}