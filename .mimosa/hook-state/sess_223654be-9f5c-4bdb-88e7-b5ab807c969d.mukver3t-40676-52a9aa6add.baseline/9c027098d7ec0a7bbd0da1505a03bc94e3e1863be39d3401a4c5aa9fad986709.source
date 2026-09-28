/**
 * Sidebar.tsx — 会话历史侧栏
 *
 * 自定义列表 + AntD Dropdown + Menu onClick (可靠)
 * 支持新建 / 搜索 / 重命名 / 删除
 */

import { useMemo, useState } from 'react'
import { Button, Input, Empty, Dropdown, Tooltip } from 'antd'
import { PlusOutlined, SearchOutlined, DeleteOutlined, EditOutlined, EllipsisOutlined } from '@ant-design/icons'
import type { Conversation } from '../stores/conversation'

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

  const filtered = useMemo(() => {
    if (!searchQuery) return conversations
    return conversations.filter((c) =>
      (c.title || '新会话').toLowerCase().includes(searchQuery.toLowerCase()),
    )
  }, [conversations, searchQuery])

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

  const getMenu = (conv: Conversation) => ({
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
        onDelete(conv.id)
      } else if (key === 'rename') {
        openRename(conv)
      }
    },
  })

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

      {/* 会话列表 */}
      <div style={{ flex: 1, overflow: 'auto' }}>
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
          filtered.map((conv) => {
            const isActive = conv.id === activeId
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
          })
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
