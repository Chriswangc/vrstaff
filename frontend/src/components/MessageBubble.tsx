/**
 * MessageBubble.tsx — 消息气泡（角色徽章 + Markdown + 流式光标）
 */

import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Message } from '../stores/conversation'
import type { AgentRole } from '../stores/chat'

interface Props {
  message: Message
  role: AgentRole
  isStreaming: boolean
}

function formatTime(iso: string): string {
  if (!iso) return ''
  return new Date(iso).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

export default function MessageBubble({ message, role, isStreaming }: Props) {
  const isUser = message.role === 'user'

  return (
    <div style={{
      display: 'flex',
      gap: 10,
      padding: '14px 0',
      flexDirection: isUser ? 'row-reverse' : 'row',
      animation: 'fadeIn 0.25s ease',
    }}>
      {/* 头像/徽章 */}
      <div style={{
        width: 32, height: 32, borderRadius: 8,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        fontSize: 13, fontWeight: 600, color: '#fff', flexShrink: 0,
        background: isUser ? '#475569' : role.color,
      }}>
        {isUser ? '我' : role.badge}
      </div>

      {/* 消息主体 */}
      <div style={{ maxWidth: '72%', minWidth: 80 }}>
        {/* 角色标签 */}
        {!isUser && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 5 }}>
            <span style={{
              width: 20, height: 20, borderRadius: 5,
              background: role.color, color: '#fff',
              display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
              fontSize: 11, fontWeight: 600,
            }}>{role.badge}</span>
            <span style={{ fontSize: 12, color: '#334155', fontWeight: 500 }}>{role.name}</span>
            <span style={{ fontSize: 11, color: '#94a3b8' }}>{formatTime(message.created_at)}</span>
          </div>
        )}
        {isUser && (
          <div style={{ textAlign: 'right', fontSize: 11, color: '#94a3b8', marginBottom: 5 }}>
            {formatTime(message.created_at)}
          </div>
        )}

        {/* 内容 */}
        <div className="markdown-body" style={{
          padding: '10px 14px',
          borderRadius: 10,
          fontSize: 14,
          lineHeight: 1.65,
          wordBreak: 'break-word',
          background: isUser ? '#2563eb' : '#fff',
          color: isUser ? '#fff' : '#1e293b',
          border: isUser ? 'none' : '1px solid #e2e8f0',
        }}>
          {message.content ? (
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
              {message.content}
            </ReactMarkdown>
          ) : null}
          {isStreaming && (
            <span style={{
              display: 'inline-block',
              width: 7, height: 16,
              background: '#2563eb', borderRadius: 1,
              animation: 'blink 1s steps(2) infinite',
              verticalAlign: 'text-bottom', marginLeft: 2,
            }} />
          )}
        </div>
      </div>
    </div>
  )
}