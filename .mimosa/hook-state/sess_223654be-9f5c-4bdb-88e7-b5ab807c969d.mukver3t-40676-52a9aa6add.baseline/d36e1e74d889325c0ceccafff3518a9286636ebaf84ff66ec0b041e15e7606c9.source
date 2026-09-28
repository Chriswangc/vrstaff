/**
 * TopBar.tsx — 顶部标题栏
 *
 * 极简: 左侧面包屑 + 右侧视图上下文状态 + 视图特定操作按钮.
 * 上下文状态实时反映当前视图的核心指标 (chat 消息数 / docs 文档数 / graph 节点数).
 */

import { Layout, Breadcrumb, Button, Space, Badge } from 'antd'
import { HomeOutlined, MessageOutlined, FileTextOutlined, ApartmentOutlined } from '@ant-design/icons'
import type { View } from './LeftNav'
import { useConversationStore } from '../stores/conversation'
import { useDocumentsStore } from '../stores/documents'
import { useChatStore } from '../stores/chat'

const { Header } = Layout

export type ViewAction = {
  key: string
  label: string
  icon?: React.ReactNode
  onClick?: () => void
  primary?: boolean
}

interface TopBarProps {
  view: View
  actions?: ViewAction[]
}

const PAGE_TITLES: Record<View, string> = {
  chat: '对话',
  docs: '知识库',
  graph: '图谱',
  extensions: '拓展',
  admin: '管理',
  dashboard: '首页大盘',
}

export default function TopBar({ view, actions = [] }: TopBarProps) {
  // 视图上下文状态 (实时反映 store 数据)
  const conversations = useConversationStore((s) => s.conversations)
  const activeConvId = useConversationStore((s) => s.activeConversationId)
  const activeConv = conversations.find((c) => c.id === activeConvId)
  const activeMessageCount = activeConv?.messages?.length ?? 0
  const isStreaming = useChatStore((s) => s.isStreaming)

  const documents = useDocumentsStore((s) => s.documents)
  const documentCount = documents.length
  const totalChunks = documents.reduce((sum, d) => sum + (d.chunk_count || 0), 0)

  // graph 视图上下文 (从 nodes/edges 计数)
  const graphStats = (window as any).__VRSTAFF_GRAPH_STATS__ ?? null

  const contextStatus = (() => {
    switch (view) {
      case 'chat':
        return (
          <Space size={12} style={{ color: 'var(--text-secondary)', fontSize: 13 }}>
            <span>
              <MessageOutlined style={{ marginRight: 4 }} />
              {activeMessageCount} 条消息
            </span>
            {isStreaming && (
              <Badge status="processing" text="生成中" />
            )}
          </Space>
        )
      case 'docs':
        return (
          <Space size={12} style={{ color: 'var(--text-secondary)', fontSize: 13 }}>
            <span>
              <FileTextOutlined style={{ marginRight: 4 }} />
              {documentCount} 文档 · {totalChunks} 分块
            </span>
          </Space>
        )
      case 'graph':
        return graphStats ? (
          <Space size={12} style={{ color: 'var(--text-secondary)', fontSize: 13 }}>
            <span>
              <ApartmentOutlined style={{ marginRight: 4 }} />
              {graphStats.nodes} 节点 · {graphStats.edges} 关系
            </span>
          </Space>
        ) : null
      default:
        return null
    }
  })()

  return (
    <Header
      style={{
        height: 'var(--topbar-height)',
        lineHeight: 'var(--topbar-height)',
        padding: '0 24px',
        background: 'var(--bg-canvas)',
        borderBottom: '1px solid var(--border-default)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 24 }}>
        <Breadcrumb
          items={[
            {
              href: '#',
              title: (
                <Space size={4}>
                  <HomeOutlined />
                  <span>VRstaff</span>
                </Space>
              ),
            },
            { title: PAGE_TITLES[view] },
          ]}
        />
        {contextStatus}
      </div>
      <Space size={8}>
        {actions.map((a) => (
          <Button
            key={a.key}
            type={a.primary ? 'primary' : 'default'}
            icon={a.icon}
            onClick={a.onClick}
            size="small"
          >
            {a.label}
          </Button>
        ))}
      </Space>
    </Header>
  )
}
