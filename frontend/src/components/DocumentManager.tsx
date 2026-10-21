/**
 * DocumentManager.tsx — 知识库文档管理页（Linear 风格重构）
 *
 * - 上传区：极简虚线框 + 文字，不用 AntD Dragger 云朵图标
 * - 状态标签：浅灰底色，不用彩色 Tag
 * - 进度条：纯色骨架，不用渐变；阶段文字 12px 灰色
 * - 加载状态：表格行骨架，不用 Spin 旋转
 * - 删除 ⏳ emoji 改为纯文字提示
 */

import { useEffect, useState } from 'react'
import { Button, Space, Table, Upload, App as AntApp, Modal, Select, Switch, Space as AntSpace, Input } from 'antd'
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
import { useNavigationStore } from '../stores/navigation'
import { updateDocumentPermissions, type ImportedDocument } from '../api/documents'
import { listTeams, type AdminTeam } from '../api/admin'
import DocumentPreview from './DocumentPreview'
import SemanticTag from './SemanticTag'
import { docStatusTone } from '../theme/semantic'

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

  // 文档权限编辑 Modal 状态
  const [permDoc, setPermDoc] = useState<ImportedDocument | null>(null)
  const [permIsPublic, setPermIsPublic] = useState(true)
  const [permSecurity, setPermSecurity] = useState<'public' | 'internal' | 'confidential'>('public')
  const [permStatus, setPermStatus] = useState<'draft' | 'published' | 'archived'>('published')
  const [permDeny, setPermDeny] = useState<string>('')
  const [permSaving, setPermSaving] = useState(false)
  const [permTeam, setPermTeam] = useState<string>('')
  const [teams, setTeams] = useState<AdminTeam[]>([])

  // ============================================================
  // 引用来源跳转落地: 高亮 + 滚动到目标行
  // ============================================================
  // ⚠️ 必须等 documents 加载完再定位: 跳转请求可能早于 fetchDocuments 返回,
  //   此时 documents 为空, 直接找行会找不到 —— 那正是"点了没反应"。
  //   所以把 docId 存起来, 一旦列表里出现它就落地。
  const [highlightId, setHighlightId] = useState<string | null>(null)
  const pendingDocId = useNavigationStore((s) => s.pendingDocId)

  useEffect(() => {
    if (pendingDocId) setHighlightId(pendingDocId)
  }, [pendingDocId])

  useEffect(() => {
    if (!highlightId) return
    const row = document.querySelector(`[data-doc-row-id="${highlightId}"]`)
    if (!row) return
    row.scrollIntoView({ behavior: 'smooth', block: 'center' })
    // 高亮只留一瞬: 让用户看到"定位到了", 又不至于一直挂着黄底
    const t = setTimeout(() => setHighlightId(null), 2400)
    return () => clearTimeout(t)
  }, [highlightId, documents])

  // ⭐ 目标文档不存在时如实告知, 不能静默什么都不做 ——
  //   文档可能已被删除, 或用户对该文档无权限(权限过滤下检索侧仍可能有缓存结果)。
  useEffect(() => {
    if (!pendingDocId || loading || documents.length === 0) return
    useNavigationStore.getState().consumePendingDoc()
    if (!documents.some((d) => d.id === pendingDocId)) {
      message.warning('未找到该来源文档，可能已被删除或无访问权限')
    }
  }, [pendingDocId, documents, loading, message])

  // ============================================================
  // 原文件预览
  // ============================================================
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

  // 引用来源跳转时: 先按现有逻辑高亮定位, 若请求了预览则同时打开弹窗。
  // ⚠️ 必须等 documents 加载完 —— 跳转请求可能早于列表返回, 此刻
  //   找不到 doc 对象, 直接开预览会传 undefined (那正是"点了没反应")。
  useEffect(() => {
    if (!pendingDocId) return
    if (loading || documents.length === 0) return
    const nav = useNavigationStore.getState()
    const wantsPreview = nav.consumeOpenPreview()
    if (!wantsPreview) return
    const target = documents.find((d) => d.id === pendingDocId)
    if (target) setPreviewDoc(target)
    // 找不到时不做提示: 上面的"未找到该来源文档" effect 已经负责告知,
    // 这里再弹一次就是同一件事说两遍
  }, [pendingDocId, documents, loading])

  const openPermModal = (doc: ImportedDocument) => {
    setPermDoc(doc)
    setPermIsPublic(!!doc.is_public)
    setPermSecurity((doc.security_level as any) || 'public')
    setPermStatus((doc.doc_status as any) || 'published')
    setPermTeam(doc.team_id || 'team_default')
    try {
      const arr = doc.read_deny_user ? JSON.parse(doc.read_deny_user) : []
      setPermDeny(Array.isArray(arr) ? arr.join(', ') : '')
    } catch { setPermDeny('') }
  }

  /** 重置默认权限 (公开 + public 密级 + published 状态 + 空黑名单) */
  const resetPermToDefault = () => {
    setPermIsPublic(true)
    setPermSecurity('public')
    setPermStatus('published')
    setPermDeny('')
  }

  /**
   * 计算最终访问范围预览 (根据 4 级权限校验链)
   * 返回"哪些角色/用户能看/不能看"的纯文本说明
   */
  const getAccessPreview = (): { visibleTo: string[]; hiddenFrom: string[] } => {
    const visibleTo: string[] = []
    const hiddenFrom: string[] = []

    // 1. status 检查
    if (permStatus === 'draft') {
      hiddenFrom.push('除作者 + admin 外所有用户')
    } else if (permStatus === 'archived') {
      hiddenFrom.push('除 admin 外所有用户 (不进检索)')
    }

    // 2. security_level
    if (permSecurity === 'internal') {
      hiddenFrom.push('无 doc:read:internal 权限的用户 (默认仅 editor/admin)')
    } else if (permSecurity === 'confidential') {
      hiddenFrom.push('无 doc:read:confidential 权限的用户 (仅 admin)')
    }

    // 3. is_public
    if (!permIsPublic) {
      hiddenFrom.push('非同团队 + 非作者用户')
    } else {
      visibleTo.push('所有认证用户 (前提是密级+状态允许)')
    }

    // 4. read_deny_user
    const denyList = permDeny.split(',').map(s => s.trim()).filter(Boolean)
    if (denyList.length > 0) {
      hiddenFrom.unshift(`黑名单用户: ${denyList.join(', ')}`)
    }

    if (visibleTo.length === 0 && hiddenFrom.length === 0) {
      visibleTo.push('所有认证用户 (默认)')
    }
    return { visibleTo, hiddenFrom }
  }

  const savePerm = async () => {
    if (!permDoc) return
    setPermSaving(true)
    try {
      await updateDocumentPermissions(permDoc.id, {
        is_public: permIsPublic,
        security_level: permSecurity,
        doc_status: permStatus,
        read_deny_user: permDeny.split(',').map(s => s.trim()).filter(Boolean),
        team_id: permTeam,
      })
      message.success('权限已更新')
      setPermDoc(null)
      store.fetchDocuments()
    } catch (e: any) {
      message.error(e.message || '更新失败')
    } finally {
      setPermSaving(false)
    }
  }

  useEffect(() => {
    store.fetchDocuments().then(() => {
      if (store.documents.some((d) => d.status === 'processing')) {
        store.startPolling()
      }
    })
    listTeams().then(res => setTeams(res.teams)).catch(() => {})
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

  const handleUpload = async (file: File) => {
    try {
      await store.upload(file)
    } catch {
      // 错误由 store.error + useEffect 展示
    }
    return false
  }

  const handleDelete = (id: string, name: string, processing: boolean) => {
    if (processing) {
      message.warning('该文档正在导入中，请等待完成后再删除')
      return
    }
    modal.confirm({
      title: '删除文档',
      content: `确定删除「${name}」？将同时清理向量分块、图谱 Document 节点并重建 BM25 索引。`,
      okText: '删除',
      okType: 'danger',
      onOk: async () => {
        await store.remove(id)
        message.success('已删除')
      },
    })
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
    return <SemanticTag tone={docStatusTone(record.status)}>{map[record.status] ?? record.status}</SemanticTag>
  }

  const renderProgress = (record: any) => {
    if (record.status === 'processing') {
      return (
        <div style={{ minWidth: 160 }}>
          <div
            className="skeleton"
            style={{ height: 6, width: '100%', borderRadius: 3, background: 'var(--brand)' }}
          />
          <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)', marginTop: 2 }}>
            {record.stage || '排队中'}
          </div>
        </div>
      )
    }
    if (record.status === 'error') {
      return (
        <span style={{ fontSize: 'var(--text-sm)', color: 'var(--danger)' }}>
          {(record.error_msg || '未知错误').slice(0, 80)}
        </span>
      )
    }
    return (
      <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)' }}>
        {record.chunk_count} 块 · {record.entity_count} 实体 · {record.relation_count} 关系
      </span>
    )
  }

  const columns = [
    {
      title: '文件名',
      dataIndex: 'name',
      key: 'name',
      render: (name: string, record: any) => {
        const t = typeTag(record.type)
        const clickable = canPreview(record)
        return (
          <Space>
            <span style={{ color: t.color }}>{t.icon}</span>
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
              title={clickable ? '点击预览原文件' : '导入完成后可预览'}
              style={{
                fontWeight: 500,
                cursor: clickable ? 'pointer' : 'default',
                color: clickable ? 'var(--brand)' : undefined,
              }}
            >
              {name}
            </span>
          </Space>
        )
      },
    },
    {
      title: '类型',
      dataIndex: 'type',
      key: 'type',
      width: 90,
      render: (type: string) => {
        const t = typeTag(type)
        // ⚠️ 不能给 antd Tag 的 color prop 传 var() —— 会被当"自定义色"
        //   做反色 (深底白字压浅色 token)。SemanticTag 用受控 style 上色。
        return <SemanticTag tone={t.color}>{type.toUpperCase()}</SemanticTag>
      },
    },
    { title: '大小', dataIndex: 'size', key: 'size', width: 80,
      render: (size: number) => `${(size / 1024).toFixed(0)} KB` },
    { title: '导入进度 / 结果', key: 'progress', width: 220,
      render: (_: any, record: any) => renderProgress(record) },
    { title: '状态', dataIndex: 'status', key: 'status', width: 90,
      render: (_: any, record: any) => renderStatus(record) },
    { title: '导入时间', dataIndex: 'created_at', key: 'created_at', width: 150,
      render: (t: string) => new Date(t).toLocaleString('zh-CN', { hour12: false }) },
    {
      title: '操作',
      key: 'action',
      width: 110,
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
            onClick={() => handleDelete(record.id, record.name, record.status === 'processing')}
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

        <Table
          columns={columns}
          dataSource={documents}
          rowKey="id"
          loading={loading && documents.length === 0 ? {
            indicator: <SpinSkeleton />,
            spinning: true,
          } : false}
          size="middle"
          pagination={false}
          locale={{ emptyText: '暂无导入文档' }}
          rowClassName="doc-table-row"
          // ⭐ data-doc-row-id: 跳转高亮的锚点。antd Table 会把它透传到
          //   渲染出的 <tr>, 于是 scrollIntoView/querySelector 能定位到行。
          //   ⭐ 同时按目标行加高亮 class —— 只滚动不标高亮的话, 行滚动到
          //   视口中间后用户根本看不出是哪一行(表格行高很矮)。
          onRow={(record) => ({
            'data-doc-row-id': record.id,
            className: highlightId === record.id ? 'doc-row-highlight' : undefined,
          } as React.HTMLAttributes<HTMLTableRowElement>)}
        />

        {anyProcessing && (
          <div style={styles.processingTip}>
            后台导入进行中，此页面可离开，完成后列表自动更新
          </div>
        )}
      </div>

      {/* 文档权限编辑 Modal (SPEC 2.5 节 PUT /api/documents/{id}/permissions) */}
      <Modal
        title={permDoc ? `编辑权限 — ${permDoc.name}` : '编辑权限'}
        open={!!permDoc}
        onCancel={() => setPermDoc(null)}
        onOk={savePerm}
        confirmLoading={permSaving}
        okText="保存"
        cancelText="取消"
        width={620}
        footer={[
          <Button key="reset" onClick={resetPermToDefault} disabled={permSaving}>
            重置默认
          </Button>,
          <Button key="cancel" onClick={() => setPermDoc(null)} disabled={permSaving}>
            取消
          </Button>,
          <Button
            key="ok"
            type="primary"
            loading={permSaving}
            onClick={savePerm}
          >
            保存
          </Button>,
        ]}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* 1. 可见性 (公开/私密) */}
          <div>
            <div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)', fontWeight: 500 }}>
              1. 可见性 (is_public)
            </div>
            <AntSpace>
              <Switch
                checked={permIsPublic}
                onChange={setPermIsPublic}
                checkedChildren="公开"
                unCheckedChildren="私密"
              />
              <span style={{ color: 'var(--text-tertiary)', fontSize: 12 }}>
                {permIsPublic
                  ? '所有认证用户可见'
                  : '仅同团队 / 作者可见'}
              </span>
            </AntSpace>
          </div>

          {/* 1.5. 团队归属 (可转移文档到不同团队) */}
          <div>
            <div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)', fontWeight: 500 }}>
              1.5 团队归属 (team_id)
            </div>
            <Select
              value={permTeam}
              onChange={(v) => setPermTeam(v)}
              style={{ width: '100%' }}
              placeholder="选择团队"
              options={teams.map(t => ({ value: t.id, label: t.name }))}
            />
            <div style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', marginTop: 4 }}>
              非公开文档仅同团队成员可见. 转移团队可改变文档归属.
            </div>
          </div>

          {/* 2. 密级 */}
          <div>
            <div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)', fontWeight: 500 }}>
              2. 密级 (security_level)
            </div>
            <Select
              value={permSecurity}
              onChange={(v) => setPermSecurity(v)}
              style={{ width: '100%' }}
              placeholder="选择密级"
              options={[
                { value: 'public', label: '公开 (public) — 所有用户可读' },
                { value: 'internal', label: '内部 (internal) — 需要 doc:read:internal 权限 (editor/admin)' },
                { value: 'confidential', label: '机密 (confidential) — 需要 doc:read:confidential 权限 (仅 admin)' },
              ]}
            />
            <div style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', marginTop: 4 }}>
              密级与用户角色绑定: viewer 仅能读 public; editor 可读 public+internal; admin 可读全部
            </div>
          </div>

          {/* 3. 文档状态 */}
          <div>
            <div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)', fontWeight: 500 }}>
              3. 文档状态 (doc_status)
            </div>
            <Select
              value={permStatus}
              onChange={(v) => setPermStatus(v)}
              style={{ width: '100%' }}
              placeholder="选择状态"
              options={[
                { value: 'draft', label: '草稿 (draft) — 仅作者 + admin 可见' },
                { value: 'published', label: '已发布 (published) — 按权限规则可见' },
                { value: 'archived', label: '已归档 (archived) — 不进检索, 仅 admin 可查' },
              ]}
            />
          </div>

          {/* 4. 黑名单 */}
          <div>
            <div style={{ marginBottom: 6, color: 'var(--text-secondary)', fontSize: 'var(--text-base)', fontWeight: 500 }}>
              4. 黑名单 user_id (read_deny_user)
            </div>
            <Input
              value={permDeny}
              onChange={(e) => setPermDeny(e.target.value)}
              placeholder="例如 user_abc123, user_def456"
              allowClear
            />
            <div style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', marginTop: 4 }}>
              黑名单优先级最高, 即使公开/同团队也被拒绝
            </div>
          </div>

          {/* 5. 访问范围实时预览 */}
          {(() => {
            const { visibleTo, hiddenFrom } = getAccessPreview()
            return (
              <div
                style={{
                  padding: 12,
                  background: 'var(--bg-hover)',
                  borderRadius: 'var(--radius-lg)',
                  border: '1px solid var(--border-default)',
                  marginTop: 4,
                }}
              >
                <div style={{ fontSize: 'var(--text-sm)', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 6 }}>
                  访问范围预览
                </div>
                {visibleTo.length > 0 && (
                  <div style={{ fontSize: 'var(--text-sm)', color: 'var(--success)', marginBottom: 4 }}>
                    可见: {visibleTo.join(' / ')}
                  </div>
                )}
                {hiddenFrom.length > 0 && (
                  <div style={{ fontSize: 'var(--text-sm)', color: 'var(--danger)' }}>
                    不可见: {hiddenFrom.join(' / ')}
                  </div>
                )}
              </div>
            )
          })()}
        </div>
      </Modal>

      {/* 原文件预览弹窗 (PDF 原生 / DOCX 转 HTML / MD·TXT 文本) */}
      <DocumentPreview doc={previewDoc} onClose={() => setPreviewDoc(null)} />
    </div>
  )
}

/* 骨架 loading（代替 AntD Spin 旋转图标） */
function SpinSkeleton() {
  return <div className="skeleton" style={{ width: 60, height: 16, borderRadius: 4 }} />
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
