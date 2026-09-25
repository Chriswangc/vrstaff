/**
 * ChatWindow.tsx — 对话主区域 (经典左右头像 · AI 宽文档式回答 · 操作按钮)
 *
 * v4 重构要点:
 *   - 头像布局: AI 头像居左 / 用户头像居右, 与内容并排 (经典 IM 结构)
 *   - AI 回答: 去气泡去卡片, 宽文档式排版 (markdown-body 结构化, 占满对话栏宽)
 *   - 用户消息: 保留浅色卡片右对齐
 *   - AI 回答底部: 操作按钮行 (复制 / 重新生成 / 点赞 / 点踩) + 免责声明
 *   - 思考过程: AI 内容上方独立折叠区, 与正文对齐
 */

import { useRef, useEffect, useMemo, useState, memo } from 'react'
import {
  Welcome,
  Sender,
  Prompts,
  type PromptsProps,
} from '@ant-design/x'
import { Avatar, Space, Tag, Button, Tooltip, Input, message } from 'antd'
import { XMarkdown } from '@ant-design/x-markdown'
import {
  UserOutlined,
  RobotOutlined,
  ThunderboltOutlined,
  CopyOutlined,
  CheckOutlined,
  RedoOutlined,
  LikeOutlined,
  LikeFilled,
  DislikeOutlined,
  DislikeFilled,
  EditOutlined,
  LinkOutlined,
} from '@ant-design/icons'
import { useConversationStore, type Message } from '../stores/conversation'
import { useChatStore, type ThinkingStep, type SourceItem } from '../stores/chat'
import { submitFeedback } from '../api/chat'

const SUGGESTIONS: PromptsProps['items'] = [
  { key: '1', label: '故障排查流程是什么？' },
  { key: '2', label: '转工单的判定标准' },
  { key: '3', label: '故障与优化代码发版流程？' },
  { key: '4', label: '故障评级与追溯' },
]

const INTENT_LABEL: Record<string, string> = {
  knowledge: '知识查询',
  business: '业务流程',
  troubleshoot: '故障排查',
  claim: '工单服务',
  transfer: '转人工',
  general: '',
}

const INTENT_COLOR: Record<string, string> = {
  knowledge: 'blue',
  business: 'cyan',
  troubleshoot: 'orange',
  claim: 'purple',
  transfer: 'red',
  general: 'default',
}

// 布局 token (Linear × Notion 文档风)
const LAYOUT = {
  avatarSize: 32,
  avatarGap: 12,           // 头像与内容的间距
  messageGap: 28,          // 消息之间的垂直呼吸
  chatMaxWidth: 1080,      // 主区域总宽
  contentMaxWidth: 920,    // AI 宽文档内容最大宽 (去气泡后放大)
  userMaxWidth: 720,       // 用户消息卡片最大宽
  borderRadius: 8,
}

// ============================================================
// AI 回答底部操作按钮 (复制 / 重新生成 / 点赞 / 点踩)
// ============================================================
function MessageActions({
  msg,
  isLast,
  onRegenerate,
}: {
  msg: Message
  isLast: boolean
  onRegenerate: () => void
}) {
  const [feedback, setFeedback] = useState<'up' | 'down' | null>(null)
  const [copied, setCopied] = useState(false)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(msg.content)
      setCopied(true)
      message.success('已复制到剪贴板')
      setTimeout(() => setCopied(false), 1500)
    } catch {
      message.error('复制失败')
    }
  }

  const handleFeedback = async (rating: 'up' | 'down') => {
    const next = feedback === rating ? null : rating
    setFeedback(next)
    if (next) {
      try {
        await submitFeedback(msg.id, rating)
      } catch {
        // 反馈失败不阻塞 UI (后端当前仅记日志)
      }
    }
  }

  const btnStyle = { color: 'var(--text-tertiary)', fontSize: 12 } as React.CSSProperties

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 4,
        marginTop: 12,
        paddingTop: 10,
        borderTop: '1px solid var(--border-subtle)',
      }}
    >
      <Tooltip title="复制">
        <Button
          type="text"
          size="small"
          icon={copied ? <CheckOutlined style={{ color: 'var(--success)' }} /> : <CopyOutlined />}
          onClick={handleCopy}
          style={btnStyle}
        >
          复制
        </Button>
      </Tooltip>

      {isLast && (
        <Tooltip title="重新生成">
          <Button
            type="text"
            size="small"
            icon={<RedoOutlined />}
            onClick={onRegenerate}
            style={btnStyle}
          >
            重新生成
          </Button>
        </Tooltip>
      )}

      <Tooltip title="有帮助">
        <Button
          type="text"
          size="small"
          icon={feedback === 'up' ? <LikeFilled style={{ color: 'var(--brand)' }} /> : <LikeOutlined />}
          onClick={() => handleFeedback('up')}
          style={{
            ...btnStyle,
            color: feedback === 'up' ? 'var(--brand)' : 'var(--text-tertiary)',
          }}
        >
          有用
        </Button>
      </Tooltip>

      <Tooltip title="需改进">
        <Button
          type="text"
          size="small"
          icon={feedback === 'down' ? <DislikeFilled style={{ color: 'var(--danger)' }} /> : <DislikeOutlined />}
          onClick={() => handleFeedback('down')}
          style={{
            ...btnStyle,
            color: feedback === 'down' ? 'var(--danger)' : 'var(--text-tertiary)',
          }}
        >
          无用
        </Button>
      </Tooltip>

      <span
        style={{
          marginLeft: 'auto',
          fontSize: 11,
          color: 'var(--text-tertiary)',
        }}
      >
        以上信息仅供参考，以最新技术文档为准。
      </span>
    </div>
  )
}

// ============================================================
// 思考过程 — AI 内容上方, 与正文对齐
// ============================================================
function ThinkingBlock({
  steps,
  isStreaming,
}: {
  steps: ThinkingStep[]
  isStreaming: boolean
}) {
  if (steps.length === 0) {
    if (isStreaming) {
      return (
        <div
          style={{
            padding: '8px 12px',
            background: 'var(--bg-subtle)',
            border: '1px dashed var(--border-default)',
            borderRadius: LAYOUT.borderRadius,
            color: 'var(--text-tertiary)',
            fontSize: 12,
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            marginBottom: 10,
          }}
        >
          <ThunderboltOutlined spin />
          正在分析您的问题…
        </div>
      )
    }
    return null
  }
  return (
    <div
      style={{
        padding: '10px 12px',
        background: 'var(--bg-subtle)',
        border: '1px dashed var(--border-default)',
        borderRadius: LAYOUT.borderRadius,
        marginBottom: 10,
        fontSize: 12,
      }}
    >
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          color: 'var(--text-tertiary)',
          letterSpacing: 0.4,
          textTransform: 'uppercase',
          marginBottom: 6,
        }}
      >
        思考过程 ({steps.length} 步)
      </div>
      {steps.map((s, i) => (
        <div
          key={i}
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            gap: 6,
            color: 'var(--text-secondary)',
            lineHeight: 1.5,
            padding: '2px 0',
          }}
        >
          <span style={{ color: 'var(--brand)', fontWeight: 600, flexShrink: 0 }}>
            {i + 1}.
          </span>
          <span style={{ fontWeight: 500 }}>{s.label}</span>
          {s.desc && (
            <span style={{ color: 'var(--text-tertiary)' }}>· {s.desc}</span>
          )}
          {s.data?.intent && (
            <Tag
              color={INTENT_COLOR[s.data.intent] || 'blue'}
              style={{ margin: '0 0 0 4px', fontSize: 10, lineHeight: '14px', padding: '0 4px' }}
            >
              {INTENT_LABEL[s.data.intent] || s.data.intent}
            </Tag>
          )}
          {s.data?.result_count !== undefined && (
            <Tag
              color={s.data.result_count > 0 ? 'green' : 'default'}
              style={{ margin: '0 0 0 2px', fontSize: 10, lineHeight: '14px', padding: '0 4px' }}
            >
              {s.data.result_count} 条
            </Tag>
          )}
        </div>
      ))}
    </div>
  )
}

// ============================================================
// 引用来源面板 (Phase 4/5 溯源闭环) — 回答下方展示检索 chunk 来源
// ============================================================
function SourcesPanel({ sources }: { sources: SourceItem[] }) {
  if (!sources.length) return null
  return (
    <div
      className="sources-panel"
      style={{
        marginTop: 12,
        padding: '10px 12px',
        background: 'var(--bg-subtle)',
        border: '1px solid var(--border-subtle)',
        borderRadius: LAYOUT.borderRadius,
      }}
    >
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          color: 'var(--text-tertiary)',
          letterSpacing: 0.4,
          marginBottom: 6,
        }}
      >
        <LinkOutlined /> 引用来源 ({sources.length})
      </div>
      {sources.map((s, i) => (
        <div
          key={i}
          className="citation-chip"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '4px 0',
            fontSize: 12,
            color: 'var(--text-secondary)',
          }}
        >
          <span
            style={{
              color: 'var(--brand)',
              fontWeight: 600,
              flexShrink: 0,
              fontSize: 11,
            }}
          >
            [{i + 1}]
          </span>
          <span style={{ fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {s.title}
          </span>
          {s.source && (
            <span style={{ color: 'var(--text-tertiary)', fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {s.source}
            </span>
          )}
          <Tag
            color={s.score >= 0.6 ? 'green' : s.score > 0 ? 'orange' : 'default'}
            style={{ margin: '0 0 0 auto', fontSize: 10, lineHeight: '16px', padding: '0 6px', flexShrink: 0 }}
          >
            {s.score > 0 ? `相关度 ${s.score.toFixed(2)}` : '来源'}
          </Tag>
        </div>
      ))}
    </div>
  )
}

// memo 化的 Markdown 块 (Phase 5 性能): 流式时只有最后一条消息变化,
// memo 让历史消息的 markdown 跳过重渲染 (每 token 全列表重渲染的根治)
const MemoMarkdown = memo(function MemoMarkdown({ content }: { content: string }) {
  return (
    <div className="markdown-body" style={{ color: 'var(--text-primary)' }}>
      <XMarkdown>{String(content ?? '')}</XMarkdown>
    </div>
  )
})

// ============================================================
// 单条消息行 — 经典左右头像布局
// AI:    [头像] [宽文档内容 + 操作按钮]
// 用户:                    [浅色卡片] [头像]
// ============================================================
export default function ChatWindow() {
  const scrollRef = useRef<HTMLDivElement>(null)
  // 可控钉底 (Phase 5): 用户上滚阅读历史时解除自动跟随, 滚回底部恢复
  const stickToBottomRef = useRef(true)
  const conversationStore = useConversationStore()
  const chatStore = useChatStore()

  const messages: Message[] = conversationStore.activeMessages?.() ?? []
  const isStreaming = chatStore.isStreaming
  const thinkingSteps = chatStore.thinkingSteps
  const currentRole = chatStore.currentRole
  const stopGeneration = chatStore.stopGeneration
  const sources = chatStore.sources

  const lastMessage = messages[messages.length - 1]
  const lastContent = lastMessage?.content || ''

  // Phase 5: 消息编辑状态 (仅一条处于编辑中)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editingText, setEditingText] = useState('')

  useEffect(() => {
    if (scrollRef.current && stickToBottomRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages.length, lastContent, thinkingSteps.length])

  const handleScroll = () => {
    const el = scrollRef.current
    if (!el) return
    stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
  }

  const handleSend = async (value: string) => {
    if (!value.trim()) return
    if (!conversationStore.activeConversation()) {
      conversationStore.create()
    }
    await chatStore.sendMessage(value.trim())
  }

  // 重新生成 (Phase 5 截断式): 删除"目标用户消息及其后"的全部本地消息,
  // 再重发该用户消息 — 修复旧实现"追加式重发"重复污染上下文的缺陷
  const handleRegenerate = (aiMsg: Message) => {
    if (isStreaming) return
    const idx = messages.findIndex((m) => m.id === aiMsg.id)
    for (let i = idx - 1; i >= 0; i--) {
      if (messages[i].role === 'user') {
        const userContent = messages[i].content
        conversationStore.truncateFrom(messages[i].id)
        chatStore.sendMessage(userContent)
        return
      }
    }
  }

  // 编辑用户消息 (Phase 5): 截断该消息及其后 → 以新内容重发
  const handleEditMessage = (userMsg: Message, newContent: string) => {
    if (isStreaming || !newContent.trim()) return
    conversationStore.truncateFrom(userMsg.id)
    chatStore.sendMessage(newContent.trim())
  }

  const FOLLOW_UP_PROMPTS: PromptsProps['items'] = useMemo(() => {
    if (!lastContent || isStreaming) return []
    return [
      { key: 'fu1', label: '展开详细配置示例' },
      { key: 'fu2', label: '相关文档链接' },
      { key: 'fu3', label: '总结要点' },
    ]
  }, [lastContent, isStreaming])

  // AI 宽文档渲染 (XMarkdown 流式, 无气泡无卡片)
  const renderMessageRow = (msg: Message, isLast: boolean) => {
    const isUser = msg.role === 'user'
    const intentFromStep = thinkingSteps[0]?.data?.intent as string | undefined
    const showThinking =
      !isUser &&
      isLast &&
      (thinkingSteps.length > 0 || isStreaming) &&
      !(msg.content && !isStreaming)

    const avatar = (
      <Avatar
        size={LAYOUT.avatarSize}
        style={{
          background: isUser ? 'var(--bg-active)' : 'var(--brand)',
          color: isUser ? 'var(--text-secondary)' : '#fff',
          flexShrink: 0,
        }}
        icon={isUser ? <UserOutlined /> : <RobotOutlined />}
      />
    )

    // ---------- 用户消息: 右对齐 [卡片] [头像] ----------
    if (isUser) {
      // Phase 5: 消息编辑 — 截断该消息及其后, 以新内容重发
      const editing = editingId === msg.id
      return (
        <div
          key={msg.id}
          style={{
            display: 'flex',
            justifyContent: 'flex-end',
            alignItems: 'flex-start',
            gap: LAYOUT.avatarGap,
            marginBottom: LAYOUT.messageGap,
          }}
        >
          <div style={{ maxWidth: LAYOUT.userMaxWidth, minWidth: 0 }}>
            {editing ? (
              <div
                style={{
                  background: 'var(--bg-subtle)',
                  border: '1px solid var(--brand-soft-hover)',
                  borderRadius: LAYOUT.borderRadius,
                  padding: 10,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                <Input.TextArea
                  value={editingText}
                  onChange={(e) => setEditingText(e.target.value)}
                  autoSize={{ minRows: 1, maxRows: 6 }}
                  autoFocus
                />
                <Space size={8} style={{ justifyContent: 'flex-end' }}>
                  <Button size="small" onClick={() => setEditingId(null)}>
                    取消
                  </Button>
                  <Button
                    size="small"
                    type="primary"
                    disabled={!editingText.trim()}
                    onClick={() => {
                      handleEditMessage(msg, editingText)
                      setEditingId(null)
                    }}
                  >
                    发送
                  </Button>
                </Space>
              </div>
            ) : (
              <>
                <div
                  style={{
                    background: 'var(--brand-soft)',
                    border: '1px solid var(--brand-soft-hover)',
                    borderRadius: LAYOUT.borderRadius,
                    padding: '12px 16px',
                    color: 'var(--text-primary)',
                    fontSize: 14,
                    lineHeight: 1.6,
                    wordBreak: 'break-word',
                  }}
                >
                  {msg.content}
                </div>
                {/* 编辑入口: 仅最后一条用户消息且非流式中 (编辑 = 截断重发) */}
                {isLast && !isStreaming && (
                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 4 }}>
                    <Button
                      type="text"
                      size="small"
                      icon={<EditOutlined />}
                      style={{ fontSize: 11, color: 'var(--text-tertiary)', padding: '0 4px', height: 20 }}
                      onClick={() => {
                        setEditingId(msg.id)
                        setEditingText(msg.content)
                      }}
                    >
                      编辑
                    </Button>
                  </div>
                )}
              </>
            )}
          </div>
          {avatar}
        </div>
      )
    }

    // ---------- AI 消息: 左对齐 [头像] [宽文档] ----------
    return (
      <div
        key={msg.id}
        style={{
          display: 'flex',
          justifyContent: 'flex-start',
          alignItems: 'flex-start',
          gap: LAYOUT.avatarGap,
          marginBottom: LAYOUT.messageGap,
        }}
      >
        {avatar}
        <div style={{ flex: 1, minWidth: 0, maxWidth: LAYOUT.contentMaxWidth }}>
          {/* 名字 + 意图 tag */}
          <Space size={8} style={{ marginBottom: 6 }}>
            <span style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-primary)' }}>
              {currentRole.name}
            </span>
            {intentFromStep && INTENT_LABEL[intentFromStep] && (
              <Tag color={INTENT_COLOR[intentFromStep]} style={{ margin: 0, fontSize: 11 }}>
                {INTENT_LABEL[intentFromStep]}
              </Tag>
            )}
          </Space>

          {showThinking && (
            <ThinkingBlock steps={thinkingSteps} isStreaming={isStreaming} />
          )}

          {/* 宽文档式回答: memo 化 — 流式时历史消息不重渲染 */}
          <MemoMarkdown content={String(msg.content ?? '')} />

          {/* 引用来源 (Phase 4/5): 最后一条 AI 消息 + 有检索来源时展示 */}
          {isLast && !isUser && sources.length > 0 && <SourcesPanel sources={sources} />}

          {/* 操作按钮: 流式结束后展示 */}
          {msg.content && !isStreaming && (
            <MessageActions
              msg={msg}
              isLast={isLast}
              onRegenerate={() => handleRegenerate(msg)}
            />
          )}
        </div>
      </div>
    )
  }

  // 空状态
  if (messages.length === 0) {
    return (
      <div
        ref={scrollRef}
        style={{
          height: '100%',
          overflow: 'auto',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <div
          style={{
            flex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '24px',
          }}
        >
          <Welcome
            icon="https://mdn.alipayobjects.com/huamei_iwk9zp/afts/img/A*s5sNRo5LjfQAAAAAAAAAAAAADgCCAQ/fr/original"
            title="VRstaff 企业知识助手"
            description="基于企业内部文档的智能问答 — 知识查询 · 故障排查 · 业务流程 · 工单服务"
            style={{ maxWidth: 560 }}
          />
        </div>
        <div style={{ padding: '0 24px 24px', maxWidth: LAYOUT.chatMaxWidth, margin: '0 auto', width: '100%' }}>
          <Prompts
            items={SUGGESTIONS}
            onItemClick={(info) => handleSend(info.data.label as string)}
            styles={{
              item: {
                width: 'calc(50% - 6px)',
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-canvas)',
                border: '1px solid var(--border-default)',
              },
              itemContent: { fontSize: 13 },
            }}
          />
        </div>
        <div style={{ padding: '0 24px 24px', maxWidth: LAYOUT.chatMaxWidth, margin: '0 auto', width: '100%' }}>
          <Sender
            placeholder="输入您的问题..."
            onSubmit={handleSend}
            onCancel={stopGeneration}
            loading={isStreaming}
          />
        </div>
      </div>
    )
  }

  // 有消息 — 宽文档列表
  return (
    <div ref={scrollRef} onScroll={handleScroll} style={{ height: '100%', overflow: 'auto' }}>
      <div
        style={{
          maxWidth: LAYOUT.chatMaxWidth,
          margin: '0 auto',
          padding: '24px 24px 12px',
        }}
      >
        {messages.map((msg, i) => renderMessageRow(msg, i === messages.length - 1))}

        {/* 快捷追问 */}
        {!isStreaming && FOLLOW_UP_PROMPTS.length > 0 && (
          <div style={{ marginTop: 8 }}>
            <Prompts
              items={FOLLOW_UP_PROMPTS}
              onItemClick={(info) => handleSend(info.data.label as string)}
              styles={{
                item: {
                  width: 'auto',
                  borderRadius: 'var(--radius-md)',
                  background: 'var(--bg-canvas)',
                  border: '1px solid var(--border-default)',
                },
                itemContent: { fontSize: 12 },
              }}
            />
          </div>
        )}
      </div>

      {/* 输入框 sticky 底部 */}
      <div
        style={{
          maxWidth: LAYOUT.chatMaxWidth,
          margin: '0 auto',
          padding: '12px 24px 20px',
          position: 'sticky',
          bottom: 0,
          background: 'var(--bg-glass)',
          backdropFilter: 'blur(12px)',
          WebkitBackdropFilter: 'blur(12px)',
          borderTop: '1px solid var(--border-subtle)',
        }}
      >
        <Sender
          placeholder="输入您的问题..."
          onSubmit={handleSend}
          onCancel={stopGeneration}
          loading={isStreaming}
        />
      </div>
    </div>
  )
}
