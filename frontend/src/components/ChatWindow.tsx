/**
 * ChatWindow.tsx — 对话主区域
 *
 * 包含: 思考过程面板（流式时显示） + 消息列表 + 空状态引导
 */

import { useRef, useEffect } from 'react'
import { useChatStore } from '../stores/chat'
import type { Message } from '../stores/conversation'
import MessageBubble from './MessageBubble'
import ThinkingProcess from './ThinkingProcess'

interface Props {
  messages: Message[]
  onSuggestionClick: (q: string) => void
}

const suggestions = [
  '支付网关报 ERR-SYS5001 怎么处理？',
  '订单系统的支付流程是怎样的？',
  '如何提交一个新工单？',
  '权限系统怎么申请权限？',
]

export default function ChatWindow({ messages, onSuggestionClick }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const chatStore = useChatStore()
  const { isThinking, thinkingSteps, isStreaming, currentRole } = chatStore

  // 自动滚动到底部
  const lastContent = messages[messages.length - 1]?.content || ''
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages.length, lastContent, thinkingSteps.length])

  if (messages.length === 0) {
    return (
      <div ref={scrollRef} style={{ flex: 1, overflowY: 'auto', padding: '20px 24px' }}>
        <div style={{
          display: 'flex', flexDirection: 'column', alignItems: 'center',
          justifyContent: 'center', height: '100%', textAlign: 'center',
        }}>
          <div style={{
            width: 56, height: 56, borderRadius: 12,
            background: 'linear-gradient(135deg, #2563eb, #1e40af)',
            color: '#fff', fontSize: 22, fontWeight: 700,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            marginBottom: 16,
          }}>知</div>
          <h2 style={{ fontSize: 20, fontWeight: 600, color: '#1e293b', marginBottom: 6 }}>
            企业知识库智能助手
          </h2>
          <p style={{ color: '#94a3b8', fontSize: 13, marginBottom: 24 }}>
            系统文档 · 故障排查 · 业务流程 · 工单服务
          </p>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center', maxWidth: 520 }}>
            {suggestions.map((q) => (
              <button
                key={q}
                onClick={() => onSuggestionClick(q)}
                style={{
                  padding: '7px 14px', background: '#fff',
                  border: '1px solid #e2e8f0', borderRadius: 18,
                  cursor: 'pointer', fontSize: 13, color: '#475569',
                  transition: 'all 0.15s',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.borderColor = '#2563eb'
                  e.currentTarget.style.color = '#2563eb'
                  e.currentTarget.style.background = '#eff6ff'
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.borderColor = '#e2e8f0'
                  e.currentTarget.style.color = '#475569'
                  e.currentTarget.style.background = '#fff'
                }}
              >{q}</button>
            ))}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div ref={scrollRef} style={{ flex: 1, overflowY: 'auto', padding: '20px 24px' }}>
      <div style={{ maxWidth: 780, margin: '0 auto' }}>
        {(isThinking || thinkingSteps.length > 0) && (
          <ThinkingProcess steps={thinkingSteps} isThinking={isThinking} />
        )}
        {messages.map((msg, i) => (
          <MessageBubble
            key={msg.id}
            message={msg}
            role={msg.role === 'assistant' ? currentRole : { name: '我', badge: '我', color: '#475569' }}
            isStreaming={isStreaming && i === messages.length - 1 && msg.role === 'assistant'}
          />
        ))}
      </div>
    </div>
  )
}