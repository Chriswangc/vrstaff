/**
 * DocumentManager.tsx — 知识库文档管理页（异步导入 + 进度条）
 *
 * 上传秒回 → 后台流水线（解析/分块/向量化/LLM抽取/图谱）
 * → 2 秒轮询进度 → 列表内实时进度条 + 阶段文字
 */

import { useEffect } from 'react'
import { Upload, Table, Button, Space, Tag, Progress, App as AntApp } from 'antd'
import { InboxOutlined, DeleteOutlined, FileTextOutlined, FilePdfOutlined, FileMarkdownOutlined } from '@ant-design/icons'
import { useDocumentsStore } from '../stores/documents'

const { Dragger } = Upload

/** 文件类型 → 图标与颜色 */
function typeTag(type: string) {
  const map: Record<string, { color: string; icon: React.ReactNode }> = {
    pdf: { color: 'red', icon: <FilePdfOutlined /> },
    docx: { color: 'blue', icon: <FileTextOutlined /> },
    markdown: { color: 'purple', icon: <FileMarkdownOutlined /> },
    text: { color: 'default', icon: <FileTextOutlined /> },
  }
  return map[type] || { color: 'default', icon: <FileTextOutlined /> }
}

export default function DocumentManager() {
  const store = useDocumentsStore()
  const { message, modal } = AntApp.useApp()
  const { documents, uploading, loading, error, lastResult } = store

  useEffect(() => {
    store.fetchDocuments().then(() => {
      // 页面打开时如有处理中的文档（如刷新页面），恢复轮询
      if (store.documents.some((d) => d.status === 'processing')) {
        store.startPolling()
      }
    })
    return () => store.stopPolling()
  }, [])

  // 上传已受理提示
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
    return false // 阻止 antd 自动上传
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

  /** 状态列 */
  const renderStatus = (record: any) => {
    switch (record.status) {
      case 'processing':
        return <Tag color="processing">导入中</Tag>
      case 'ok':
        return <Tag color="success">完成</Tag>
      case 'partial':
        return <Tag color="warning">部分成功</Tag>
      case 'error':
        return <Tag color="error">失败</Tag>
      default:
        return <Tag>{record.status}</Tag>
    }
  }

  /** 进度列（导入中显示进度条 + 阶段；完成显示统计） */
  const renderProgress = (record: any) => {
    if (record.status === 'processing') {
      return (
        <div style={{ minWidth: 160 }}>
<Progress
                percent={record.progress || 0}
                size="small"
                status="active"
                strokeColor="#1677ff"
              />
          <div style={{ fontSize: 11, color: '#94a3b8', marginTop: 2 }}>
            {record.stage || '排队中'}
          </div>
        </div>
      )
    }
    if (record.status === 'error') {
      return (
        <span style={{ fontSize: 12, color: '#dc2626' }}>
          {(record.error_msg || '未知错误').slice(0, 80)}
        </span>
      )
    }
    return (
      <span style={{ fontSize: 12, color: '#64748b' }}>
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
        return (
          <Space>
            <span style={{ color: 'var(--color-text-secondary)', marginRight: 4 }}>
              {t.icon}
            </span>
            <span style={{ fontWeight: 500 }}>{name}</span>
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
        return <Tag color={t.color}>{type.toUpperCase()}</Tag>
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
      width: 70,
      render: (_: any, record: any) => (
        <Button
          type="text"
          danger
          disabled={record.status === 'processing'}
          icon={<DeleteOutlined />}
          onClick={() => handleDelete(record.id, record.name, record.status === 'processing')}
        />
      ),
    },
  ]

  const anyProcessing = documents.some((d) => d.status === 'processing')

  return (
    <div style={{ padding: 24, height: '100%', overflowY: 'auto' }}>
      <div style={{ maxWidth: 1100, margin: '0 auto' }}>
        <h2 style={{ fontSize: 18, marginBottom: 4 }}>知识库文档管理</h2>
        <p style={{ color: '#94a3b8', fontSize: 13, marginBottom: 20 }}>
          上传 PDF / Word / Markdown 文档，后台自动完成：解析 → 分块向量化（可被对话检索）→ LLM 实体抽取（写入图谱）。
          上传后无需等待，进度实时显示在列表中。
        </p>

        <Dragger
          accept=".pdf,.docx,.md,.markdown,.txt"
          showUploadList={false}
          multiple={false}
          disabled={uploading}
          beforeUpload={handleUpload}
          style={{ marginBottom: 24, background: '#f8fafc' }}
        >
          <p className="ant-upload-drag-icon">
            <InboxOutlined />
          </p>
          <p className="ant-upload-text" style={{ fontSize: 14 }}>
            {uploading ? '正在上传文件...' : '点击或拖拽文件到此处上传'}
          </p>
          <p className="ant-upload-hint" style={{ fontSize: 12 }}>
            支持 PDF / DOCX / MD / TXT，单文件 ≤ 20MB；同名重复上传自动替换
          </p>
        </Dragger>

        <Table
          columns={columns}
          dataSource={documents}
          rowKey="id"
          loading={loading && documents.length === 0}
          size="middle"
          pagination={false}
          locale={{ emptyText: '暂无导入文档' }}
        />

        {anyProcessing && (
          <div style={{ marginTop: 12, fontSize: 12, color: 'var(--color-text-secondary)', textAlign: 'center' }}>
            ⏳ 后台导入进行中，此页面可离开，完成后列表自动更新
          </div>
        )}
      </div>
    </div>
  )
}