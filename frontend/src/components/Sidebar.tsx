/**
 * Sidebar.tsx — 对话历史侧边栏
 */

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

export default function Sidebar({ conversations, activeId, onSelect, onCreate, onDelete }: Props) {
  return (
    <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* 新建按钮 */}
      <div style={{ padding: '14px' }}>
        <button
          onClick={onCreate}
          style={{
            width: '100%',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 6,
            padding: '9px',
            background: '#2563eb',
            color: '#fff',
            border: 'none',
            borderRadius: 8,
            fontSize: 13,
            fontWeight: 500,
            cursor: 'pointer',
          }}
        >
          <PlusOutlined />
          新建会话
        </button>
      </div>

      <div style={{ padding: '4px 18px 8px', fontSize: 11, color: '#94a3b8', fontWeight: 500, letterSpacing: 0.5 }}>
        历史会话
      </div>

      {/* 会话列表 */}
      <div style={{ flex: 1, overflowY: 'auto', padding: '0 10px' }}>
        {conversations.length === 0 && (
          <div style={{ textAlign: 'center', padding: '36px 16px', color: '#94a3b8', fontSize: 13 }}>
            暂无历史会话
            <div style={{ fontSize: 11, marginTop: 4 }}>点击上方按钮开始</div>
          </div>
        )}
        {conversations.map((conv) => (
          <div
            key={conv.id}
            onClick={() => onSelect(conv.id)}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '10px 8px',
              marginBottom: 2,
              borderRadius: 8,
              cursor: 'pointer',
              border: '1px solid transparent',
              background: conv.id === activeId ? '#eff6ff' : undefined,
              borderColor: conv.id === activeId ? '#bfdbfe' : undefined,
              transition: 'background 0.12s',
            }}
            onMouseEnter={(e) => {
              if (conv.id !== activeId) e.currentTarget.style.background = '#f8fafc'
            }}
            onMouseLeave={(e) => {
              if (conv.id !== activeId) e.currentTarget.style.background = 'transparent'
            }}
          >
            <div style={{
              width: 3, height: 28, borderRadius: 2, flexShrink: 0,
              background: conv.id === activeId ? '#2563eb' : 'transparent',
            }} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{
                fontSize: 13, color: '#1e293b', marginBottom: 3,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              }}>{conv.title}</div>
              <div style={{ display: 'flex', gap: 8, fontSize: 11, color: '#94a3b8' }}>
                <span>{formatTime(conv.updated_at)}</span>
                {conv.message_count ? <span>{conv.message_count} 条</span> : null}
              </div>
            </div>
            <button
              onClick={(e) => { e.stopPropagation(); onDelete(conv.id) }}
              style={{
                border: 'none', background: 'none', color: '#cbd5e1',
                cursor: 'pointer', padding: 4, borderRadius: 4, opacity: 0,
                transition: 'opacity 0.12s', flexShrink: 0,
              }}
              onMouseEnter={(e) => { e.currentTarget.style.opacity = '1' }}
            >
              <DeleteOutlined />
            </button>
          </div>
        ))}
      </div>

      <div style={{ padding: '10px 18px', fontSize: 11, color: '#cbd5e1', borderTop: '1px solid #f1f5f9' }}>
        VRstaff v2.0
      </div>
    </div>
  )
}