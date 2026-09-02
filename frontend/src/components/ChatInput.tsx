/**
 * ChatInput.tsx — 消息输入区
 */

import { useState, useRef, useEffect } from 'react'

interface Props {
  disabled: boolean
  onSend: (message: string) => void
}

const quickTags = ['故障排查', '业务流程', '工单服务', '权限申请']

export default function ChatInput({ disabled, onSend }: Props) {
  const [text, setText] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 96) + 'px'
  }, [text])

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const handleSend = () => {
    const trimmed = text.trim()
    if (!trimmed || trimmed.length > 500 || disabled) return
    onSend(trimmed)
    setText('')
  }

  return (
    <div style={{
      padding: 'var(--space-md) var(--space-2xl) var(--space-lg)',
      background: 'var(--color-bg)',
      borderTop: '1px solid var(--color-border)',
      flexShrink: 0,
    }}>
      {/* 快捷标签 */}
      <div style={{ maxWidth: 780, margin: '0 auto', display: 'flex', gap: 8, marginBottom: 8 }}>
        {quickTags.map((tag) => (
          <button
            key={tag}
            onClick={() => onSend(tag)}
            disabled={disabled}
            style={{
              padding: '2px 12px',
              background: 'var(--color-bg-section)',
              border: '1px solid var(--color-border-light)',
              borderRadius: 'var(--radius-sm)',
              fontSize: 'var(--font-size-caption)',
              color: 'var(--color-text-secondary)',
              cursor: disabled ? 'not-allowed' : 'pointer',
              transition: 'all 0.2s ease',
            }}
            onMouseEnter={(e) => {
              if (!disabled) {
                e.currentTarget.style.borderColor = 'var(--color-primary)'
                e.currentTarget.style.color = 'var(--color-primary)'
              }
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.borderColor = 'var(--color-border-light)'
              e.currentTarget.style.color = 'var(--color-text-secondary)'
            }}
          >{tag}</button>
        ))}
      </div>

      {/* 输入区 */}
      <div style={{
        maxWidth: 780, margin: '0 auto',
        background: 'var(--color-bg)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-md)',
        transition: 'border-color 0.2s ease, box-shadow 0.2s ease',
      }}>
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          placeholder="请描述您的问题，越精准简洁越容易得到你想要的！"
          style={{
            display: 'block', width: '100%',
            padding: 'var(--space-sm) var(--space-md)',
            border: 'none', outline: 'none',
            background: 'transparent',
            fontSize: 'var(--font-size-body)', fontFamily: 'inherit',
            lineHeight: 'var(--line-height-body)',
            resize: 'none', color: 'var(--color-text)',
            maxHeight: 96,
          }}
        />
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
          gap: 10, padding: '4px 10px 8px',
        }}>
          <span style={{
            fontSize: 'var(--font-size-micro)',
            color: text.length > 500 ? 'var(--color-error)' : 'var(--color-text-tertiary)',
          }}>{text.length}/500</span>
          <button
            onClick={handleSend}
            disabled={!text.trim() || disabled}
            style={{
              padding: '4px 16px',
              background: !text.trim() || disabled ? 'var(--color-text-tertiary)' : 'var(--color-primary)',
              color: '#fff', border: 'none', borderRadius: 'var(--radius-md)',
              fontSize: 'var(--font-size-caption)', fontWeight: 500,
              cursor: !text.trim() || disabled ? 'not-allowed' : 'pointer',
              transition: 'background 0.2s ease',
            }}
          >发送</button>
        </div>
      </div>
    </div>
  )
}