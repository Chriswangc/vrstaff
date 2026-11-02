/**
 * ExtensionManager.tsx — 扩展源管理 (MCP / API / 内置 WeKnora)
 * 替换原只读 WeknoraManager
 */

import { useState, useEffect, useCallback } from 'react'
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
import type { ExtensionItem, ExtensionTestResult } from '../api/extensions'
import { presentExtensionStatus } from './extensionStatus'
import SemanticTag from './SemanticTag'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import { useDrawerEscape } from '../hooks/useDrawerEscape'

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

  // 检测结果 Drawer
  const [testResult, setTestResult] = useState<{
    ext: ExtensionItem
    data: ExtensionTestResult
  } | null>(null)

  // 配置 JSON 编辑器状态
  const [configText, setConfigText] = useState('{}')
  const [configError, setConfigError] = useState<string | null>(null)
  const [extType, setExtType] = useState<'mcp' | 'api'>('mcp')

  useEffect(() => {
    store.load()
  }, [])

  // ⭐⭐⭐ 8-W: ESC 兜底 —— 因为检测结果抽屉用了 `autoFocus={false}`,
  //   焦点不在面板里 ⇒ rc-drawer 自己的 ESC 处理器收不到按键
  //   ⇒ 必须由本 hook 在 document 上兜, 否则**ESC 关不掉这个抽屉**。
  //   ⚠️ 这条不是假设: 8-W 第一轮浏览器级回归就在 extensions.spec.ts 上红了一次
  //   (点「检测」→ 抽屉列出工具 → 按 ESC → 抽屉还在)。
  const closeTestDrawer = useCallback(() => setTestResult(null), [])
  useDrawerEscape(!!testResult, closeTestDrawer)

  // ⭐ 批次 8-T: 扩展源列表取不到 ⇒ 显示「取不到」, 不显示空表。
  const extensionPhase = fetchPhase({
    loading: store.loading,
    error: store.error,
    count: store.extensions.length,
  })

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
    // ⚠️ 文案必须跟**结论**走, 不能一律说"返回 N 条结果":
    //   工具型 MCP server 没有检索工具, 它返回的是"可达 + 发现了哪些工具",
    //   硬套"返回 N 条结果"就变成了另一句谎话。
    if (res.ok) {
      const tools = res.tools?.length
      message.success(
        tools
          ? `检测通过, 发现 ${tools} 个工具`
          : `检测通过${res.result_count != null ? `, 返回 ${res.result_count} 条结果` : ''}`,
      )
    } else {
      message.error(res.error || res.detail || '检测失败')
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
      width: 120,
      // ⚠️ 状态列必须显示**真实结论**, 不是"启用了就是运行中"。
      //   过去这里是 `s === 'active' ? 运行中 : 错误`, 而后端把 status 在
      //   启动期写死成 'active' —— 于是连不上的 WeKnora 也显示「运行中」。
      //   映射抽到 extensionStatus.ts(纯函数, 可穷举测试)。
      render: (_s: string, r: ExtensionItem) => {
        const p = presentExtensionStatus(r)
        const icon = p.isError
          ? <CloseCircleOutlined />
          : p.label === '运行中'
            ? <CheckCircleOutlined />
            : undefined
        return (
          <Tooltip title={p.hint}>
            <SemanticTag tone={p.tone} icon={icon}>
              {p.label}
            </SemanticTag>
          </Tooltip>
        )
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
          {/* ⚠️ 图标按钮必须自带 aria-label: Tooltip 的 title 只在悬停时挂到
              aria-describedby 上, 屏幕阅读器与自动化都拿不到名字 —— 表现是
              "按钮存在但读不出它干什么"。Tooltip 继续负责视觉提示。 */}
          <Tooltip title="检测">
            <Button
              type="text" size="small" aria-label={`检测 ${r.name}`}
              icon={<ApiOutlined />} onClick={() => handleTest(r)}
            />
          </Tooltip>
          <Tooltip title="编辑">
            <Button
              type="text" size="small" aria-label={`编辑 ${r.name}`}
              icon={<EditOutlined />} onClick={() => openEdit(r)}
            />
          </Tooltip>
          <Tooltip title={r.id === 'ext_weknora_builtin' ? '内置不可删除' : '删除'}>
            <Button
              type="text" size="small" danger
              aria-label={`删除 ${r.name}`}
              disabled={r.id === 'ext_weknora_builtin'}
              onClick={() => handleDelete(r)}
            />
          </Tooltip>
        </Space>
      ),
    },
  ]

  return (
    <div className="ext-block ext-block--p-24-h-full-ov-auto-bg-bg-app">
      <div className="ext-block-mb ext-block-mb--mb-16-d-flex-jc-between-ai-center">
        <div>
          <h3 className="ext-box ext-box--m-0-c-primary">扩展源</h3>
          <div className="ext-box-c ext-box-c--c-muted-fs-sm-mt-4">
            MCP 服务器 / 自定义 API · 已启用扩展源参与 RAG 检索
            <br />
            「状态」列显示的是**检测结果** —— 点行内「检测」按钮可更新(只读探测, 不发副作用)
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
        // ⭐⭐ 批次 8-T: **必须显式声明 emptyText** ——
        //   不声明就落回 antd 默认的「暂无数据」, 于是"取不到"与"真的没配"同形。
        //   而表头还写着「MCP 服务器 / 自定义 API · 已启用扩展源参与 RAG 检索」,
        //   用户会以为一个扩展源都没配 (内置 WeKnora + demo MCP server 都在)。
        locale={{
          emptyText: (
            <FetchNotice
              phase={extensionPhase}
              error={store.error}
              emptyText="还没有配置扩展源。"
              onRetry={() => void store.load()}
            />
          ),
        }}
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

      {/* 检测结果 Drawer */}
      <Drawer
        title={testResult ? `检测结果 — ${testResult.ext.name}` : ''}
        open={!!testResult}
        onClose={closeTestDrawer}
        // ⭐⭐⭐ 8-W: 响应式宽度 —— 窄屏上 560px 固定宽会把抽屉推出视口。
        //   与 stores/drawer.ts 的 DRAWER_WIDTHS 同一套写法 (min + 100vw)。
        width="min(560px, 100vw)"
        /**
         * ⭐⭐⭐ 8-W: **非模态** —— 与全局抽屉 AppDrawer 同一条规则。
         *   antd Drawer 默认带全屏遮罩 (rc-drawer: `mask` 默认 true), 它会
         *   **拦掉左栏点击** ⇒ "在设置区看检测结果 → 想切模块"这条路被堵死;
         *   遮罩还会 `autoLock` 锁住 body 滚动。
         *   ⇒ mask={false}; 规则由 frontend/tests/drawerFamily.test.tsx 统一守。
         */
        mask={false}
        /**
         * ⭐⭐ 8-W: **不抢焦点** —— 与 AppDrawer 同一条规则。
         *   非模态面板不该把用户的位置拽走。规则由 drawerFamily 守卫统一守。
         */
        autoFocus={false}
      >
        {testResult && (
          <div>
            {testResult.data.ok ? (
              <div>
                {/* ⚠️ 结论先行: 说清"到底测出了什么" —— 连通性、可用工具、
                    检索条数。这三件事对不同类型的源不一样, 混成一句
                    "返回 N 条结果"就是把工具型 server 说成检索型 server。 */}
                <div className="ext-box-mb ext-box-mb--mb-12-c-success">
                  ✓ {testResult.data.detail || '检测通过'}
                </div>
                {!!testResult.data.tools?.length && (
                  <div className="ext-box-mb-2 ext-box-mb-2--mb-12">
                    <div className="ext-box-fw ext-box-fw--fw-600-mb-6">可用工具</div>
                    <Space size={4} wrap>
                      {testResult.data.tools.map((t) => (
                        <SemanticTag key={t} tone="var(--accent-violet)">
                          {t}
                        </SemanticTag>
                      ))}
                    </Space>
                  </div>
                )}
                {testResult.data.result_count != null && (
                  <div className="ext-box-mb-3 ext-box-mb-3--mb-12-c-secondary">
                    检索返回 {testResult.data.result_count} 条结果
                  </div>
                )}
                {(testResult.data.results || []).map((r: any, i: number) => (
                  <div key={i} className="ext-box-mb-4 ext-box-mb-4--mb-12-p-12-bg-bg-hover-br-radius-md">
                    {r.title && <div className="ext-box-fw-2 ext-box-fw-2--fw-600-mb-4">{r.title}</div>}
                    <div className="ext-text ext-text--fs-base-c-secondary-ws-pre-wrap">
                      {String(r.content || '').slice(0, 500)}
                    </div>
                  </div>
                ))}
                {testResult.data.result_count != null &&
                  (!testResult.data.results || testResult.data.results.length === 0) && (
                    <Empty description="无结果" />
                  )}
              </div>
            ) : (
              <div className="ext-box-p ext-box-p--p-16-bg-danger-soft-c-danger-br-radius-md">
                ✗ {testResult.data.error || testResult.data.detail || '未知错误'}
              </div>
            )}
          </div>
        )}
      </Drawer>
    </div>
  )
}
