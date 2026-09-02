/**
 * ChatWindow.tsx — 对话主区域
 *
 * 骨架屏加载 · 文档卡片式回答 · 极简空状态
 */

import { useRef, useEffect } from 'react'
import { Skeleton } from 'antd'
import { useChatStore } from '../stores/chat'
import type { Message } from '../stores/conversation'
import MessageBubble from './MessageBubble'
import ThinkingProcess from './ThinkingProcess'

interface Props {
  messages: Message[]
  onSuggestionClick: (q: string) => void
}

const suggestions = [
  '故障排查流程是什么？',
  '转工单，转研发，转优化都是什么情形下的？',
  '故障与优化代码发版流程？',
  '故障评级与追溯',
]

export default function ChatWindow({ messages, onSuggestionClick }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const chatStore = useChatStore()
  const { isThinking, thinkingSteps, isStreaming } = chatStore

  const lastContent = messages[messages.length - 1]?.content || ''
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages.length, lastContent, thinkingSteps.length])

  /** 获取当前意图对应的服务类型标签（纯文字，无彩色） */
  const serviceLabel = (intent?: string) => {
    const m: Record<string, string> = {
      knowledge: '知识查询',
      business: '业务流程',
      troubleshoot: '故障排查',
      claim: '工单服务',
      transfer: '转人工',
      general: '',
    }
    return intent ? m[intent] || '' : ''
  }

  if (messages.length === 0) {
    return (
      <div ref={scrollRef} style={{ flex: 1, overflowY: 'auto', padding: 'var(--space-2xl)' }}>
        <div style={{
          display: 'flex', flexDirection: 'column', alignItems: 'center',
          justifyContent: 'center', height: '100%', textAlign: 'center',
        }}>
          <h2 style={{
            fontSize: 'var(--font-size-h1)', fontWeight: 600,
            color: 'var(--color-text)', marginBottom: 8,
          }}>VRstaff</h2>
          <p style={{ color: 'var(--color-text-secondary)', fontSize: 'var(--font-size-caption)', marginBottom: 24, maxWidth: 400 }}>
            系统文档 · 故障排查 · 业务流程 · 工单服务
          </p>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center', maxWidth: 520 }}>
            {suggestions.map((q) => (
              <button
                key={q}
                onClick={() => onSuggestionClick(q)}
                style={{
                  padding: '6px 14px', background: 'var(--color-bg)',
                  border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
                  cursor: 'pointer', fontSize: 'var(--font-size-caption)', color: 'var(--color-text-secondary)',
                  transition: 'all 0.2s ease',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.borderColor = 'var(--color-primary)'
                  e.currentTarget.style.color = 'var(--color-primary)'
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.borderColor = 'var(--color-border)'
                  e.currentTarget.style.color = 'var(--color-text-secondary)'
                }}
              >{q}</button>
            ))}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div ref={scrollRef} style={{ flex: 1, overflowY: 'auto', padding: 'var(--space-2xl)' }}>
      <div style={{ maxWidth: 780, margin: '0 auto' }}>

        {/* 思考过程: 默认隐藏，仅当用户点击"查看检索依据"时展开 */}
        {(isThinking || thinkingSteps.length > 0) && (
          <ThinkingProcess steps={thinkingSteps} isThinking={isThinking} />
        )}

        {/* 消息列表 */}
        {messages.map((msg, i) => {
          const isLast = i === messages.length - 1
          const isAssistant = msg.role === 'assistant'

          // 骨架屏（流式加载中，最后一条 assistant 消息内容为空时）
          if (isLast && isAssistant && isStreaming && !msg.content) {
            return (
              <div key={msg.id} style={{ padding: 'var(--space-lg) 0' }}>
                <Skeleton active paragraph={{ rows: 3 }} title={{ width: '60%' }} />
              </div>
            )
          }

          // 助手回答: 文档卡片式
          if (isAssistant && msg.content) {
            // 在消息列表中找前一条用户消息，取意图标签
            const prevUser = messages.slice(0, i).reverse().find(m => m.role === 'user')
            // 意图从最后一条 safety event 或 thinking steps 推断
            const label = serviceLabel(chatStore.thinkingSteps[0]?.data?.intent)
            return (
              <div key={msg.id} style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-lg)',
                padding: 'var(--space-xl)',
                margin: '12px 0',
                animation: 'fade-in 0.3s ease',
              }}>
                {label && (
                  <div style={{
                    fontSize: 'var(--font-size-caption)',
                    color: 'var(--color-text-secondary)',
                    marginBottom: 'var(--space-md)',
                  }}>
                    {label}
                  </div>
                )}
                <MessageBubble message={msg} isStreaming={isStreaming && isLast} />
                {/* 合规声明 + 检索依据（仅非流式最后一条显示） */}
                {!isStreaming && isLast && (
                  <div style={{
                    marginTop: 'var(--space-lg)',
                    paddingTop: 'var(--space-md)',
                    borderTop: '1px solid var(--color-border-light)',
                    fontSize: 'var(--font-size-caption)',
                    color: 'var(--color-text-tertiary)',
                    display: 'flex', justifyContent: 'space-between',
                  }}>
                    <span>以上信息仅供参考，以最新技术文档为准</span>
                    <span style={{ color: 'var(--color-primary)', cursor: 'pointer' }}>
                      查看检索依据 ▸
                    </span>
                  </div>
                )}
              </div>
            )
          }

          // 用户消息
          return <MessageBubble key={msg.id} message={msg} isStreaming={false} />
        })}
      </div>
    </div>
  )
}