/**
 * Sidebar.tsx — 会话历史侧边栏
 */

import { useMemo } from 'react'
import { PlusOutlined, DeleteOutlined } from '@ant-design/icons'
import type { Conversation } from '../stores/conversation'

interface Props {
  conversations: Conversation[]
  activeId: string | null
  onSelect: (id: string) => void
  onCreate: () => void
  onDelete: (id: string) => void
}

function formatTime(iso: string): string {
  if (!iso) return ''
  const date = new Date(iso)
  const now = new Date()
  const diff = now.getTime() - date.getTime()
  const minutes = Math.floor(diff / 60000)
  const hours = Math.floor(diff / 3600000)
  const days = Math.floor(diff / 86400000)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  if (hours < 24) return `${hours} 小时前`
  if (days < 7) return `${days} 天前`
  return date.toLocaleDateString('zh-CN')
}

/** 日期分组 */
function groupByDate(items: Conversation[]) {
  const now = new Date()
  const today = now.toDateString()
  const yesterday = new Date(now.getTime() - 86400000).toDateString()
  const groups: { label: string; items: Conversation[] }[] = [
    { label: '今天', items: [] },
    { label: '昨天', items: [] },
    { label: '更早', items: [] },
  ]
  for (const item of items) {
    const d = new Date(item.updated_at).toDateString()
    if (d === today) groups[0].items.push(item)
    else if (d === yesterday) groups[1].items.push(item)
    else groups[2].items.push(item)
  }
  return groups.filter((g) => g.items.length > 0)
}

export default function Sidebar({ conversations, activeId, onSelect, onCreate, onDelete }: Props) {
  const groups = useMemo(() => groupByDate(conversations), [conversations])

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      {/* 新建按钮 */}
      <div style={{ padding: 'var(--space-md)' }}>
        <button
          onClick={onCreate}
          style={{
            width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center',
            gap: 6, padding: '7px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
            background: 'var(--color-bg)', color: 'var(--color-text)', fontSize: 'var(--font-size-caption)',
            cursor: 'pointer', transition: 'all 0.2s ease',
          }}
          onMouseEnter={(e) => e.currentTarget.style.background = 'var(--color-bg-section)'}
          onMouseLeave={(e) => e.currentTarget.style.background = 'var(--color-bg)'}
        >
          <PlusOutlined /> 新建会话
        </button>
      </div>

      {/* 会话列表（按日期分组） */}
      <div style={{ flex: 1, overflowY: 'auto', padding: '0 10px' }}>
        {conversations.length === 0 && (
          <div style={{ textAlign: 'center', padding: '36px 16px', color: 'var(--color-text-tertiary)', fontSize: 'var(--font-size-caption)' }}>
            暂无历史会话
          </div>
        )}
        {groups.map((group) => (
          <div key={group.label} style={{ marginBottom: 8 }}>
            <div style={{
              padding: '4px 8px', fontSize: 'var(--font-size-micro)',
              color: 'var(--color-text-secondary)', fontWeight: 500,
            }}>
              {group.label}
            </div>
            {group.items.map((conv) => (
              <div
                key={conv.id}
                onClick={() => onSelect(conv.id)}
                style={{
                  padding: '8px', borderRadius: 'var(--radius-md)',
                  cursor: 'pointer', transition: 'background 0.15s',
                  background: conv.id === activeId ? 'var(--color-bg-section)' : undefined,
                  marginBottom: 2,
                }}
                onMouseEnter={(e) => {
                  if (conv.id !== activeId) e.currentTarget.style.background = 'var(--color-bg-hover)'
                }}
                onMouseLeave={(e) => {
                  if (conv.id !== activeId) e.currentTarget.style.background = 'transparent'
                }}
              >
                <div style={{
                  fontSize: 'var(--font-size-caption)', color: 'var(--color-text)',
                  overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                  marginBottom: 2,
                }}>{conv.title}</div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span style={{ fontSize: 'var(--font-size-micro)', color: 'var(--color-text-tertiary)' }}>
                    {formatTime(conv.updated_at)}
                  </span>
                  <button
                    onClick={(e) => { e.stopPropagation(); onDelete(conv.id) }}
                    style={{
                      border: 'none', background: 'none', color: 'var(--color-text-tertiary)',
                      cursor: 'pointer', padding: 2, borderRadius: 'var(--radius-sm)', opacity: 0,
                      transition: 'opacity 0.15s',
                    }}
                    onMouseEnter={(e) => { e.currentTarget.style.opacity = '1'; e.currentTarget.style.color = 'var(--color-error)' }}
                    onMouseLeave={(e) => { e.currentTarget.style.opacity = '0'; e.currentTarget.style.color = 'var(--color-text-tertiary)' }}
                  ><DeleteOutlined /></button>
                </div>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}