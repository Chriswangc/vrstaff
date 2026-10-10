/**
 * ExtensionManager.tsx — 扩展源管理 (MCP / API / 内置 WeKnora)
 * 替换原只读 WeknoraManager
 */

import { useState, useEffect } from 'react'
import {
  Table,
  Button,
  Modal,
  Form,
  Input,
  Select,
  Switch,
  Space,
  Tooltip,
  App as AntApp,
  Drawer,
  Empty,
} from 'antd'
import {
  PlusOutlined,
  EditOutlined,
  DeleteOutlined,
  ApiOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ReloadOutlined,
  SearchOutlined,
} from '@ant-design/icons'
import { useExtensionsStore } from '../stores/extensions'
import type { ExtensionItem } from '../api/extensions'
import SemanticTag from './SemanticTag'

const EXTENSION_TYPES = [
  { value: 'mcp', label: 'MCP (Model Context Protocol)', desc: 'stdio 子进程或 SSE 远程连接' },
  { value: 'api', label: '通用 HTTP API', desc: '任意 REST API, 自定义响应解析路径' },
] as const

export default function ExtensionManager() {
  const { message, modal } = AntApp.useApp()
  const store = useExtensionsStore()

  // 添加/编辑 Modal 状态
  const [editOpen, setEditOpen] = useState(false)
  const [editingExt, setEditingExt] = useState<ExtensionItem | null>(null)
  const [form] = Form.useForm()

  // 测试结果 Drawer
  const [testResult, setTestResult] = useState<{
    ext: ExtensionItem
    data: { ok: boolean; result_count?: number; results?: any[]; error?: string }
  } | null>(null)

  // 配置 JSON 编辑器状态
  const [configText, setConfigText] = useState('{}')
  const [configError, setConfigError] = useState<string | null>(null)
  const [extType, setExtType] = useState<'mcp' | 'api'>('mcp')

  useEffect(() => {
    store.load()
  }, [])

  const openCreate = () => {
    setEditingExt(null)
    setExtType('mcp')
    setConfigText('{"transport": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem"], "env": {}, "tool_name": "search"}')
    setConfigError(null)
    form.resetFields()
    setEditOpen(true)
  }

  const openEdit = (ext: ExtensionItem) => {
    setEditingExt(ext)
    setExtType(ext.type as 'mcp' | 'api')
    setConfigText(JSON.stringify(ext.config, null, 2))
    setConfigError(null)
    form.setFieldsValue({
      name: ext.name,
      description: ext.description,
      enabled: ext.enabled,
    })
    setEditOpen(true)
  }

  const validateConfig = (text: string, type: 'mcp' | 'api'): string | null => {
    let cfg: any
    try {
      cfg = JSON.parse(text)
    } catch (e: any) {
      return `JSON 解析失败: ${e.message}`
    }
    if (type === 'mcp') {
      const transport = cfg.transport || 'stdio'
      if (!['stdio', 'sse'].includes(transport)) return 'transport 必须是 stdio 或 sse'
      if (transport === 'stdio' && !cfg.command) return 'stdio 模式需要 command 字段'
      if (transport === 'sse' && !cfg.url) return 'sse 模式需要 url 字段'
    } else if (type === 'api') {
      if (!cfg.url) return 'api 模式需要 url 字段'
      if (!cfg.method) cfg.method = 'POST'
    }
    return null
  }

  const handleSubmit = async () => {
    const values = await form.validateFields()
    const err = validateConfig(configText, extType)
    if (err) {
      setConfigError(err)
      return
    }
    setConfigError(null)
    let cfg: any
    try { cfg = JSON.parse(configText) } catch { return }

    try {
      if (editingExt) {
        await store.update(editingExt.id, {
          name: values.name,
          description: values.description || '',
          config: cfg,
          enabled: values.enabled,
        })
        message.success('已更新')
      } else {
        await store.create({
          name: values.name,
          description: values.description || '',
          type: extType,
          config: cfg,
          enabled: values.enabled !== false,
        })
        message.success('已创建')
      }
      setEditOpen(false)
    } catch (e: any) {
      message.error(e.message || '操作失败')
    }
  }

  const handleTest = async (ext: ExtensionItem) => {
    const res = await store.test(ext.id, '测试查询 ' + Date.now())
    setTestResult({ ext, data: res })
    if (res.ok) {
      message.success(`测试成功, 返回 ${res.result_count || 0} 条结果`)
    } else {
      message.error(res.error || '测试失败')
    }
  }

  const handleDelete = (ext: ExtensionItem) => {
    if (ext.id === 'ext_weknora_builtin') {
      message.warning('内置 WeKnora 不可删除, 只能启用/禁用')
      return
    }
    modal.confirm({
      title: '删除扩展源',
      content: `确定删除「${ext.name}」?`,
      okText: '删除', okType: 'danger',
      onOk: async () => {
        try {
          await store.remove(ext.id)
          message.success('已删除')
        } catch (e: any) {
          message.error(e.message)
        }
      },
    })
  }

  const handleToggleEnabled = async (ext: ExtensionItem, enabled: boolean) => {
    try {
      await store.update(ext.id, { enabled })
      message.success(enabled ? '已启用' : '已禁用')
    } catch (e: any) {
      message.error(e.message)
    }
  }

  const columns = [
    {
      title: '名称',
      dataIndex: 'name',
      key: 'name',
      render: (name: string, r: ExtensionItem) => (
        <Space>
          <strong>{name}</strong>
          {r.id === 'ext_weknora_builtin' && <SemanticTag tone="var(--brand-text)" style={{ margin: 0 }}>内置</SemanticTag>}
        </Space>
      ),
    },
    {
      title: '类型',
      dataIndex: 'type',
      key: 'type',
      width: 120,
      render: (t: string) => (
        <SemanticTag
          tone={t === 'mcp' ? 'var(--accent-violet)' : t === 'api' ? 'var(--accent-cyan)' : 'var(--text-tertiary)'}
          style={{ margin: 0 }}
        >
          {t.toUpperCase()}
        </SemanticTag>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 100,
      render: (s: string, r: ExtensionItem) => {
        if (!r.enabled) return <SemanticTag tone="var(--text-tertiary)">已禁用</SemanticTag>
        return s === 'active'
          ? <SemanticTag tone="var(--success)" icon={<CheckCircleOutlined />}>运行中</SemanticTag>
          : <SemanticTag tone="var(--danger)" icon={<CloseCircleOutlined />}>错误</SemanticTag>
      },
    },
    {
      title: '启用',
      dataIndex: 'enabled',
      key: 'enabled',
      width: 80,
      render: (e: boolean, r: ExtensionItem) => (
        <Switch checked={e} onChange={(c) => handleToggleEnabled(r, c)} />
      ),
    },
    {
      title: '操作',
      key: 'action',
      width: 200,
      render: (_: any, r: ExtensionItem) => (
        <Space size={4}>
          <Tooltip title="测试"><Button type="text" size="small" icon={<ApiOutlined />} onClick={() => handleTest(r)} /></Tooltip>
          <Tooltip title="编辑"><Button type="text" size="small" icon={<EditOutlined />} onClick={() => openEdit(r)} /></Tooltip>
          <Tooltip title={r.id === 'ext_weknora_builtin' ? '内置不可删除' : '删除'}>
            <Button
              type="text" size="small" danger icon={<DeleteOutlined />}
              disabled={r.id === 'ext_weknora_builtin'}
              onClick={() => handleDelete(r)}
            />
          </Tooltip>
        </Space>
      ),
    },
  ]

  return (
    <div style={{ padding: 24, height: '100%', overflow: 'auto', background: 'var(--bg-app)' }}>
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h3 style={{ margin: 0, color: 'var(--text-primary)' }}>扩展源</h3>
          <div style={{ color: 'var(--text-tertiary)', fontSize: 12, marginTop: 4 }}>
            MCP 服务器 / 自定义 API · 已启用扩展源参与 RAG 检索
          </div>
        </div>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          添加扩展源
        </Button>
      </div>

      <Table
        dataSource={store.extensions}
        columns={columns}
        rowKey="id"
        loading={store.loading}
        size="middle"
        pagination={false}
      />

      {/* 添加/编辑 Modal */}
      <Modal
        title={editingExt ? `编辑扩展源 — ${editingExt.name}` : '添加扩展源'}
        open={editOpen}
        onCancel={() => setEditOpen(false)}
        onOk={handleSubmit}
        okText="保存"
        width={620}
      >
        <Form form={form} layout="vertical" initialValues={{ enabled: true }}>
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请输入名称' }]}
          >
            <Input placeholder="如: 文件系统 MCP" />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input placeholder="可选" />
          </Form.Item>
          {!editingExt && (
            <Form.Item label="类型">
              <Select
                value={extType}
                onChange={(v) => { setExtType(v); setConfigError(null) }}
                options={EXTENSION_TYPES.map((t) => ({ value: t.value, label: `${t.label} — ${t.desc}` }))}
              />
            </Form.Item>
          )}
          <Form.Item
            label={
              <Space>
                配置 (JSON)
                <Tooltip title="MCP: {transport, command/url, args, env, tool_name}; API: {url, method, body_template, response_path}">
                  <SearchOutlined />
                </Tooltip>
              </Space>
            }
            validateStatus={configError ? 'error' : undefined}
            help={configError || (
              extType === 'mcp'
                ? 'stdio: {transport:"stdio", command, args, env, tool_name}; sse: {transport:"sse", url, tool_name}'
                : '通用 API: {url, method, body_template, query_field, response_path, content_field}'
            )}
          >
            <Input.TextArea
              rows={8}
              value={configText}
              onChange={(e) => { setConfigText(e.target.value); setConfigError(null) }}
              style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}
            />
          </Form.Item>
          <Form.Item name="enabled" label="启用" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>

      {/* 测试结果 Drawer */}
      <Drawer
        title={testResult ? `测试结果 — ${testResult.ext.name}` : ''}
        open={!!testResult}
        onClose={() => setTestResult(null)}
        width={560}
      >
        {testResult && (
          <div>
            {testResult.data.ok ? (
              <div>
                <div style={{ marginBottom: 12, color: 'var(--success)' }}>
                  ✓ 返回 {testResult.data.result_count || 0} 条结果
                </div>
                {(testResult.data.results || []).map((r: any, i: number) => (
                  <div key={i} style={{ marginBottom: 12, padding: 12, background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)' }}>
                    {r.title && <div style={{ fontWeight: 600, marginBottom: 4 }}>{r.title}</div>}
                    <div style={{ fontSize: 13, color: 'var(--text-secondary)', whiteSpace: 'pre-wrap' }}>
                      {String(r.content || '').slice(0, 500)}
                    </div>
                  </div>
                ))}
                {(!testResult.data.results || testResult.data.results.length === 0) && (
                  <Empty description="无结果" />
                )}
              </div>
            ) : (
              <div style={{ padding: 16, background: 'var(--danger-soft)', color: 'var(--danger)', borderRadius: 'var(--radius-md)' }}>
                ✗ {testResult.data.error || '未知错误'}
              </div>
            )}
          </div>
        )}
      </Drawer>
    </div>
  )
}
