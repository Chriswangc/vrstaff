/**
 * MessageBubble.tsx — 消息渲染
 *
 * 用户: 极轻灰色文字右对齐
 * 助手: 纯文本渲染（无气泡、无角色标签、无闪烁光标）
 */

import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Message } from '../stores/conversation'

interface Props {
  message: Message
  isStreaming: boolean
}

function formatTime(iso: string): string {
  if (!iso) return ''
  return new Date(iso).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

export default function MessageBubble({ message, isStreaming }: Props) {
  // 用户消息: 极简右对齐
  if (message.role === 'user') {
    return (
      <div style={{
        textAlign: 'right', padding: '8px 0',
        animation: 'fade-in 0.2s ease',
      }}>
        <span style={{
          fontSize: 'var(--font-size-caption)',
          color: 'var(--color-text-tertiary)',
          background: 'var(--color-bg-section)',
          padding: '4px 12px',
          borderRadius: 'var(--radius-md)',
        }}>
          {message.content}
        </span>
        <span style={{
          fontSize: 'var(--font-size-micro)',
          color: 'var(--color-text-tertiary)',
          marginLeft: 8,
        }}>
          {formatTime(message.created_at)}
        </span>
      </div>
    )
  }

  // 助手消息: 纯文本渲染（无气泡、无角色徽章、无光标）
  return (
    <div style={{ padding: '4px 0', animation: 'fade-in 0.2s ease' }}>
      <div className="markdown-body" style={{
        fontSize: 'var(--font-size-body)',
        lineHeight: 'var(--line-height-body)',
        color: 'var(--color-text)',
      }}>
        {message.content ? (
          <ReactMarkdown remarkPlugins={[remarkGfm]}>
            {message.content}
          </ReactMarkdown>
        ) : null}
      </div>
    </div>
  )
}