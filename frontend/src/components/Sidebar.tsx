/**
 * Sidebar.tsx — 会话历史侧栏
 *
 * 自定义列表 + AntD Dropdown + Menu onClick (可靠)
 * 支持新建 / 搜索 / 重命名 / 删除
 */

import { useMemo, useState, useCallback } from 'react'
import { Button, Input, Empty, Dropdown, Tooltip, Modal } from 'antd'
import { PlusOutlined, SearchOutlined, DeleteOutlined, EditOutlined, EllipsisOutlined, DownOutlined, RightOutlined } from '@ant-design/icons'
import type { Conversation } from '../stores/conversation'
import { useConversationStore } from '../stores/conversation'
import { useAuthStore } from '../stores/auth'

interface Props {
  conversations: Conversation[]
  activeId: string | null
  onSelect: (id: string) => void
  onCreate: () => void
  onDelete: (id: string) => void
  onRename: (id: string, title: string) => void
}

function formatRelative(iso: string): string {
  if (!iso) return ''
  const diff = Date.now() - new Date(iso).getTime()
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  if (diff < 604_800_000) return `${Math.floor(diff / 86_400_000)} 天前`
  return new Date(iso).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}

/** 超过这个数量才提示"已加载全部" —— 否则一两页用户看不到滚动条, 提示是噪音 */
const PAGE_HINT = 50

export default function Sidebar({
  conversations,
  activeId,
  onSelect,
  onCreate,
  onDelete,
  onRename,
}: Props) {
  const [searchQuery, setSearchQuery] = useState('')
  // 重命名弹窗状态
  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null)
  const [renameTitle, setRenameTitle] = useState('')
  const [renameSaving, setRenameSaving] = useState(false)

  // ============================================================
  // ⭐ 归属分区 (2026-09-29)
  // ============================================================
  // 需求: "明显区分自己的与他人的对话"。数据前提是后端下发的
  // owner_id / owner_name (LEFT JOIN users 带出)。
  //
  // ⚠️ 本地新建的会话没有 owner_id(undefined) —— 判定归属时**必须**按
  //    "缺省即自己"处理, 否则用户刚建的会话会掉进"其他用户"区,
  //    看起来像是别人的。
  const myId = useAuthStore((s) => s.user?.id)
  const isOwn = useCallback(
    (c: Conversation) => !c.owner_id || c.owner_id === myId,
    [myId],
  )

  const filtered = useMemo(() => {
    if (!searchQuery) return conversations
    return conversations.filter((c) =>
      (c.title || '新会话').toLowerCase().includes(searchQuery.toLowerCase()),
    )
  }, [conversations, searchQuery])

  // 分区: 各区**保持原顺序**(后端按 updated_at DESC, 混排会丢掉"最近使用"语义)
  const mine = useMemo(() => filtered.filter(isOwn), [filtered, isOwn])
  const others = useMemo(() => filtered.filter((c) => !isOwn(c)), [filtered, isOwn])

  // 他人分区默认折叠 —— 他人对话是敏感内容(SPEC 1.6 隐私取向), 收起比展开安全
  const [othersExpanded, setOthersExpanded] = useState(false)

  // ⭐ 分页: 滚动到底部加载下一页
  const hasMore = useConversationStore((s) => s.hasMore)
  const loadingMore = useConversationStore((s) => s.loadingMore)
  const loadMore = useConversationStore((s) => s.loadMore)

  const handleListScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget
    // 提前 200px 触发, 否则用户要滚到最底才看到加载, 体感是"卡一下"
    if (el.scrollTop + el.clientHeight >= el.scrollHeight - 200) {
      void loadMore()
    }
  }

  const openRename = (conv: Conversation) => {
    setRenameTarget(conv)
    setRenameTitle(conv.title || '新会话')
  }

  const saveRename = async () => {
    if (!renameTarget || !renameTitle.trim()) return
    setRenameSaving(true)
    try {
      await onRename(renameTarget.id, renameTitle.trim())
      setRenameTarget(null)
    } finally {
      setRenameSaving(false)
    }
  }

  const getMenu = (conv: Conversation) => {
    const own = isOwn(conv)
    const owner = conv.owner_name || '其他用户'
    return {
      items: [
        {
          key: 'rename',
          label: '重命名',
          icon: <EditOutlined />,
        },
        {
          key: 'delete',
          label: '删除',
          danger: true,
          icon: <DeleteOutlined />,
        },
      ],
      onClick: ({ key }: { key: string }) => {
        if (key === 'delete') {
          // ⭐ 他人会话: 二次确认并**明示归属**。
          //   "删除对话?" 用户可能顺手确认; "删除 Alice 的对话?" 会让他停一下。
          //   这是"保留操作但加强确认"的落点 —— 不剥夺能力, 只让误操作
          //   需要多一次有意识的动作。
          if (own) {
            onDelete(conv.id)
          } else {
            Modal.confirm({
              title: '删除他人对话',
              content: `确定删除「${conv.title || '新会话'}」吗？这是 ${owner} 的对话，删除后无法恢复。`,
              okText: '删除',
              okType: 'danger',
              cancelText: '取消',
              // ⚠️ 必须高于侧栏自绘弹窗的 zIndex(1000), 否则确认框会被压在下面
              zIndex: 1100,
              onOk: () => onDelete(conv.id),
            })
          }
        } else if (key === 'rename') {
          if (own) {
            openRename(conv)
          } else {
            Modal.confirm({
              title: '重命名他人对话',
              content: `确定重命名 ${owner} 的对话「${conv.title || '新会话'}」吗？`,
              okText: '重命名',
              cancelText: '取消',
              zIndex: 1100,
              onOk: () => openRename(conv),
            })
          }
        }
      },
    }
  }

  /** 单条会话行 */
  const renderRow = (conv: Conversation) => {
    const isActive = conv.id === activeId
    const own = isOwn(conv)
    return (
      <div
        key={conv.id}
        onClick={() => onSelect(conv.id)}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          padding: '8px 12px',
          cursor: 'pointer',
          minHeight: 44,
          position: 'relative',
          background: isActive ? 'var(--bg-subtle)' : 'transparent',
          borderLeft: isActive ? '2px solid var(--brand)' : '2px solid transparent',
          transition: 'background 0.15s ease',
        }}
        onMouseEnter={(e) => {
          if (!isActive) e.currentTarget.style.background = 'var(--bg-hover)'
        }}
        onMouseLeave={(e) => {
          if (!isActive) e.currentTarget.style.background = 'transparent'
        }}
      >
        <div style={{ flex: 1, minWidth: 0 }}>
          <div
            style={{
              fontSize: 13,
              color: 'var(--text-primary)',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              marginBottom: 2,
              fontWeight: isActive ? 500 : 400,
            }}
          >
            {conv.title || '新会话'}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>
            {/* 他人会话额外显示归属人 —— 分区里需要一眼看出是谁的 */}
            {!own && (
              <span style={{ color: 'var(--brand)', marginRight: 6 }}>
                {conv.owner_name || '其他用户'}
              </span>
            )}
            {formatRelative(conv.updated_at)}
          </div>
        </div>
        {/* 重命名 / 删除 dropdown */}
        <Dropdown
          menu={getMenu(conv)}
          trigger={['click']}
          placement="bottomRight"
        >
          <Tooltip title="更多操作">
            <Button
              type="text"
              size="small"
              icon={<EllipsisOutlined />}
              onClick={(e) => e.stopPropagation()}
              style={{ flexShrink: 0, color: 'var(--text-tertiary)' }}
            />
          </Tooltip>
        </Dropdown>
      </div>
    )
  }

  /** 分区标题 */
  const renderSectionHeader = (label: string, count: number, collapsible?: boolean) => (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 6,
        padding: '8px 12px 4px',
        fontSize: 11,
        fontWeight: 600,
        color: 'var(--text-tertiary)',
        letterSpacing: 0.4,
        cursor: collapsible ? 'pointer' : 'default',
        userSelect: 'none',
      }}
      onClick={collapsible ? () => setOthersExpanded((v) => !v) : undefined}
    >
      {collapsible &&
        (othersExpanded ? (
          <DownOutlined style={{ fontSize: 10 }} />
        ) : (
          <RightOutlined style={{ fontSize: 10 }} />
        ))}
      {label} ({count})
    </div>
  )

  return (
    <div
      style={{
        width: 280,
        flexShrink: 0,
        borderRight: '1px solid var(--border-default)',
        background: 'var(--bg-canvas)',
        display: 'flex',
        flexDirection: 'column',
        height: '100%',
        overflow: 'hidden',
      }}
    >
      {/* 顶部: 新建 + 搜索 */}
      <div
        style={{
          padding: '12px 12px 8px',
          borderBottom: '1px solid var(--border-subtle)',
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
        }}
      >
        <Button type="primary" icon={<PlusOutlined />} block onClick={onCreate}>
          新建会话
        </Button>
        <Input
          prefix={<SearchOutlined style={{ color: 'var(--text-tertiary)' }} />}
          placeholder="搜索历史会话"
          allowClear
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          size="small"
        />
      </div>

      {/* 会话列表 — ⭐ 分区: 我的 / 其他用户(折叠), 滚动到底部加载下一页 */}
      <div
        style={{ flex: 1, overflow: 'auto' }}
        onScroll={handleListScroll}
      >
        {conversations.length === 0 ? (
          <Empty
            description="暂无历史会话"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            style={{ marginTop: 40, color: 'var(--text-tertiary)' }}
          />
        ) : filtered.length === 0 ? (
          <Empty
            description="无匹配结果"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            style={{ marginTop: 40, color: 'var(--text-tertiary)' }}
          />
        ) : (
          <>
            {renderSectionHeader('我的会话', mine.length)}
            {mine.length === 0 ? (
              <div
                style={{
                  padding: '8px 12px',
                  fontSize: 12,
                  color: 'var(--text-tertiary)',
                }}
              >
                暂无自己的会话
              </div>
            ) : (
              mine.map(renderRow)
            )}

            {/* ⚠️ 仅在真的存在他人会话时才渲染这个分区。
                普通用户后端只返回自己的会话, 若无条件渲染会得到一个
                空的"其他用户 (0)" —— 徒增视觉噪音, 还暗示"你的会话在别处"。 */}
            {others.length > 0 && (
              <>
                {renderSectionHeader('其他用户', others.length, true)}
                {othersExpanded && others.map(renderRow)}
              </>
            )}

            {/* 分页加载状态: 让用户知道还有更多, 而不是列表凭空断掉 */}
            {loadingMore && (
              <div
                style={{
                  padding: '10px 12px',
                  fontSize: 12,
                  color: 'var(--text-tertiary)',
                  textAlign: 'center',
                }}
              >
                加载中…
              </div>
            )}
            {!hasMore && conversations.length > PAGE_HINT && (
              <div
                style={{
                  padding: '10px 12px',
                  fontSize: 11,
                  color: 'var(--text-tertiary)',
                  textAlign: 'center',
                }}
              >
                已加载全部 {conversations.length} 条
              </div>
            )}
          </>
        )}
      </div>

      {/* 重命名弹窗 */}
      {renameTarget && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'var(--bg-overlay)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
          onClick={() => setRenameTarget(null)}
        >
          <div
            style={{
              width: 380,
              padding: 24,
              background: 'var(--bg-canvas)',
              border: '1px solid var(--border-default)',
              borderRadius: 'var(--radius-lg)',
              boxShadow: 'var(--shadow-md)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--text-primary)', marginBottom: 16 }}>
              重命名会话
            </div>
            <Input
              value={renameTitle}
              onChange={(e) => setRenameTitle(e.target.value)}
              onPressEnter={saveRename}
              autoFocus
              placeholder="输入新的会话名"
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
              <Button onClick={() => setRenameTarget(null)} disabled={renameSaving}>
                取消
              </Button>
              <Button type="primary" loading={renameSaving} onClick={saveRename} disabled={!renameTitle.trim()}>
                保存
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
