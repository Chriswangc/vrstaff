/**
 * ChatInput.tsx — 消息输入区（Ant Design Input.TextArea）
 */

import { useState, useRef, useEffect } from 'react'

interface Props {
  disabled: boolean
  onSend: (message: string) => void
}

export default function ChatInput({ disabled, onSend }: Props) {
  const [text, setText] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  // 自动增高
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
      padding: '12px 24px 14px',
      background: '#fff',
      borderTop: '1px solid #e2e8f0',
      flexShrink: 0,
    }}>
      <div style={{
        maxWidth: 780, margin: '0 auto',
        background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10,
        transition: 'border-color 0.15s',
      }}>
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          placeholder="请描述您的问题..."
          style={{
            display: 'block', width: '100%',
            padding: '10px 14px 4px',
            border: 'none', outline: 'none',
            background: 'transparent',
            fontSize: 14, fontFamily: 'inherit', lineHeight: 1.5,
            resize: 'none', color: '#1e293b',
            maxHeight: 96,
          }}
        />
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
          gap: 10, padding: '4px 10px 8px',
        }}>
          <span style={{
            fontSize: 11,
            color: text.length > 500 ? '#dc2626' : '#cbd5e1',
          }}>{text.length}/500</span>
          <button
            onClick={handleSend}
            disabled={!text.trim() || disabled}
            style={{
              padding: '6px 18px',
              background: !text.trim() || disabled ? '#94a3b8' : '#2563eb',
              color: '#fff', border: 'none', borderRadius: 6,
              fontSize: 13, fontWeight: 500, cursor: 'pointer',
              transition: 'background 0.15s',
            }}
          >
            {disabled ? '处理中' : '发送'}
          </button>
        </div>
      </div>
      <div style={{ textAlign: 'center', fontSize: 11, color: '#cbd5e1', marginTop: 8 }}>
        Enter 发送 · Shift + Enter 换行
      </div>
    </div>
  )
}