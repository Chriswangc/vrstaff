/**
 * TopBar.tsx — 顶部标题栏
 *
 * 极简: 左侧面包屑 + 右侧视图上下文状态 + 视图特定操作按钮 + 当前用户(右上角).
 * 上下文状态实时反映当前视图的核心指标 (chat 消息数 / docs 文档数 / graph 节点数).
 */

import { Layout, Breadcrumb, Button, Space, Badge } from 'antd'
import { HomeOutlined, MessageOutlined, FileTextOutlined } from '@ant-design/icons'
import { viewTitle, type View } from '../views'
import { useConversationStore, getMessageCount } from '../stores/conversation'
import { useDocumentsStore } from '../stores/documents'
import { useChatStore } from '../stores/chat'
import UserMenu from './UserMenu'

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
  /**
   * 覆盖面包屑标题。
   *
   * ⭐ 用于员工工作台: 那里真正的标题是**员工姓名**而不是"员工工作台",
   *   而 View 联合是静态的、装不下这个参数。传 null 表示"用注册表里的默认标题"。
   */
  titleOverride?: string | null
}

// ⚠️ 这里曾有一份本地 PAGE_TITLES 副本, 与 LeftNav 的 NAV_ITEMS、
//    navigation.ts 的 View 各维护一份 —— 三个真相源, 加视图要改三处。
//    现统一到 views.ts::viewTitle()。

export default function TopBar({ view, actions = [], titleOverride = null }: TopBarProps) {
  // 视图上下文状态 (实时反映 store 数据)
  const conversations = useConversationStore((s) => s.conversations)
  const activeConvId = useConversationStore((s) => s.activeConversationId)
  const activeConv = conversations.find((c) => c.id === activeConvId)
  // ⭐ 消息数走 getMessageCount —— 这是全项目唯一的计数口径。
  //   不能直接数 messages.length: loadFromServer 故意把 messages 置空
  //   (列表接口不返回正文, 正文由 fetchMessages 按需载入), 启动后恒为 0,
  //   于是界面显示"0 条消息"而实际有若干轮对话 —— 用户报的正是这个。
  //   也不能用 `message_count ?? messages.length`: 正文载入后旧快照仍生效。
  const activeMessageCount = getMessageCount(activeConv)
  const isStreaming = useChatStore((s) => s.isStreaming)

  const documents = useDocumentsStore((s) => s.documents)
  const documentCount = documents.length
  const totalChunks = documents.reduce((sum, d) => sum + (d.chunk_count || 0), 0)

  // ⚠️ 这里原来读 `(window as any).__VRSTAFF_GRAPH_STATS__` 给图谱视图显示
  //   "N 节点 · M 关系"。但全项目 grep 只有**这一处**读取, 没有任何写入点 ——
  //   于是这个值恒为 null, 图谱视图的 TopBar 状态永远不显示。
  //   属于典型的"看起来做了、实际是死代码"。
  //   不补写入方: GraphView 自己的 toolbar 已经在显示同样的统计
  //   (GraphView.tsx 的 stats 行), TopBar 再显示一次是重复。
  //   真要在这里显示, 应该给 GraphView 加一个 props 或 store, 而不是全局变量。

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
            { title: titleOverride ?? viewTitle(view) },
          ]}
        />
        {contextStatus}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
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
        {/* 当前用户: 右上角固定席位 (从侧栏底部迁来, 见 UserMenu.tsx) */}
        <span
          aria-hidden="true"
          style={{ width: 1, height: 20, background: 'var(--border-default)', margin: '0 4px' }}
        />
        <UserMenu />
      </div>
    </Header>
  )
}
