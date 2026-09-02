/**
 * DocumentManager.tsx — 知识库文档管理页
 *
 * 上传（拖拽/点击）→ 导入流水线（解析/分块/向量化/LLM抽取）→ 列表管理
 */

import { useEffect } from 'react'
import { Upload, Table, Button, Space, Tag, App as AntApp } from 'antd'
import { InboxOutlined, DeleteOutlined, FileTextOutlined, FilePdfOutlined, FileMarkdownOutlined } from '@ant-design/icons'
import type { UploadFile } from 'antd'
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
    store.fetchDocuments()
  }, [])

  // 导入结果通知
  useEffect(() => {
    if (lastResult) {
      const r = lastResult
      if (r.status === 'ok') {
        message.success(
          `导入成功：${r.chunk_count} 个分块已向量化，抽取 ${r.entity_count} 个实体、${r.relation_count} 条关系写入图谱`
        )
      } else {
        message.warning(
          `部分成功：${r.chunk_count} 个分块已向量化，但 LLM 实体抽取失败（图谱未更新）`
        )
      }
    }
  }, [lastResult])

  useEffect(() => {
    if (error) message.error(error)
  }, [error])

  const handleUpload = async (file: File) => {
    try {
      await store.upload(file)
    } catch {
      // store.error 已设置，通知由 useEffect 处理
    }
    return false // 阻止 antd 自动上传
  }

  const handleDelete = (id: string, name: string) => {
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

  const columns = [
    {
      title: '文件名',
      dataIndex: 'name',
      key: 'name',
      render: (name: string, record: any) => {
        const t = typeTag(record.type)
        return (
          <Space>
            <span style={{ color: t.color === 'red' ? '#dc2626' : t.color === 'blue' ? '#2563eb' : '#7c3aed' }}>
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
    { title: '大小', dataIndex: 'size', key: 'size', width: 90,
      render: (size: number) => `${(size / 1024).toFixed(0)} KB` },
    { title: '分块', dataIndex: 'chunk_count', key: 'chunk_count', width: 70 },
    { title: '实体', dataIndex: 'entity_count', key: 'entity_count', width: 70 },
    { title: '关系', dataIndex: 'relation_count', key: 'relation_count', width: 70 },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 90,
      render: (status: string) =>
        status === 'ok' ? (
          <Tag color="success">完成</Tag>
        ) : (
          <Tag color="warning">部分</Tag>
        ),
    },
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
          icon={<DeleteOutlined />}
          onClick={() => handleDelete(record.id, record.name)}
        />
      ),
    },
  ]

  return (
    <div style={{ padding: 24, height: '100%', overflowY: 'auto' }}>
      <div style={{ maxWidth: 1000, margin: '0 auto' }}>
        <h2 style={{ fontSize: 18, marginBottom: 4 }}>知识库文档管理</h2>
        <p style={{ color: '#94a3b8', fontSize: 13, marginBottom: 20 }}>
          上传 PDF / Word / Markdown 文档，自动完成：文本解析 → 分块向量化（可被对话检索）→ LLM 实体关系抽取（写入知识图谱）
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
            {uploading ? '正在导入（含 LLM 实体抽取，约需 10-60 秒）...' : '点击或拖拽文件到此处上传'}
          </p>
          <p className="ant-upload-hint" style={{ fontSize: 12 }}>
            支持 PDF / DOCX / MD / TXT，单文件 ≤ 20MB；同名文件重复上传会自动替换
          </p>
        </Dragger>

        <Table
          columns={columns}
          dataSource={documents}
          rowKey="id"
          loading={loading}
          size="middle"
          pagination={false}
          locale={{ emptyText: '暂无导入文档' }}
        />
      </div>
    </div>
  )
}