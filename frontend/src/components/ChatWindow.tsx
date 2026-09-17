/**
 * ChatWindow.tsx — 对话主区域 (AntD X RICH 设计规范重构)
 *
 * RICH 范式实现:
 *   - Role: 角色徽章 + 意图标签 (header)
 *   - Intention: 5 种意图显式标注 (知识查询/业务流程/故障排查/工单服务/转人工)
 *   - Conversation: 流式 + 打字机 + ThoughtChain 思考透明化
 *   - Hybrid UI: 气泡 + 文档引用卡片 + 快捷追问
 *
 * 设计规范:
 *   - 用户消息右对齐主蓝底白字
 *   - AI 消息左对齐白底深灰字, header 含角色+意图
 *   - ThoughtChain 嵌入气泡 footer (非独立 div)
 *   - 快捷追问 2-3 条建议在回答后
 *   - 反馈按钮 (点赞/复制) 悬停显示
 */

import { useRef, useEffect, useMemo, useState } from 'react'
import {
  Bubble,
  Welcome,
  ThoughtChain,
  Sender,
  Prompts,
  type ThoughtChainItem,
  type PromptsProps,
} from '@ant-design/x'
import { Button, Space, Tag, Tooltip, message, Typography } from 'antd'
import { XMarkdown } from '@ant-design/x-markdown'
import {
  CopyOutlined,
  LikeOutlined,
  DislikeOutlined,
  ReloadOutlined,
} from '@ant-design/icons'
import { useConversationStore, type Message } from '../stores/conversation'
import { useChatStore } from '../stores/chat'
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

export default function ChatWindow() {
  const scrollRef = useRef<HTMLDivElement>(null)
  const conversationStore = useConversationStore()
  const chatStore = useChatStore()

  const messages: Message[] = conversationStore.activeMessages?.() ?? []
  const isStreaming = chatStore.isStreaming
  const thinkingSteps = chatStore.thinkingSteps
  const currentRole = chatStore.currentRole

  const lastMessage = messages[messages.length - 1]
  const lastContent = lastMessage?.content || ''

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages.length, lastContent, thinkingSteps.length])

  // ⭐ Fix 3: step.data → ThoughtChainItem.extra (意图/实体/检索数等溯源)
  const thoughtItems: ThoughtChainItem[] = useMemo(
    () =>
      thinkingSteps.map((s) => {
        const d = (s.data || {}) as Record<string, any>
        const extras: React.ReactNode[] = []
        if (d.intent) {
          const label = INTENT_LABEL[d.intent as string] || d.intent
          extras.push(
            <Tag key="intent" color={INTENT_COLOR[d.intent as string] || 'blue'} style={{ margin: 0 }}>
              {label}
            </Tag>,
          )
        }
        if (Array.isArray(d.entities) && d.entities.length > 0) {
          d.entities.slice(0, 3).forEach((e: string) =>
            extras.push(
              <Tag key={`ent-${e}`} style={{ margin: 0 }}>
                {e}
              </Tag>,
            ),
          )
        }
        if (d.result_count !== undefined) {
          extras.push(
            <Tag
              key="count"
              color={d.result_count > 0 ? 'green' : 'default'}
              style={{ margin: 0 }}
            >
              {d.result_count} 条结果
            </Tag>,
          )
        }
        if (d.weknora_count && d.weknora_count > 0) {
          extras.push(
            <Tag key="weknora" color="purple" style={{ margin: 0 }}>
              外部 {d.weknora_count}
            </Tag>,
          )
        }
        if (d.disclaimer) {
          extras.push(
            <Tag key="disclaimer" color="orange" style={{ margin: 0 }}>
              已加声明
            </Tag>,
          )
        }
        if (d.masked) {
          extras.push(
            <Tag key="masked" color="orange" style={{ margin: 0 }}>
              已脱敏
            </Tag>,
          )
        }
        if (d.transfer) {
          extras.push(
            <Tag key="transfer" color="red" style={{ margin: 0 }}>
              转人工
            </Tag>,
          )
        }
        return {
          key: s.step,
          title: s.label,
          status: 'success' as const,
          description: s.desc,
          extra: extras.length > 0 ? (
            <Space size={4} wrap style={{ marginTop: 4 }}>
              {extras}
            </Space>
          ) : undefined,
        }
      }),
    [thinkingSteps],
  )

  // 快捷追问 (RICH 范式 Hybrid UI: 每条回答后 2-3 个建议追问)
  const FOLLOW_UP_PROMPTS: PromptsProps['items'] = useMemo(() => {
    if (!lastContent || isStreaming) return []
    return [
      { key: 'fu1', label: '展开详细配置示例' },
      { key: 'fu2', label: '相关文档链接' },
      { key: 'fu3', label: '总结要点' },
    ]
  }, [lastContent, isStreaming])

  const handleSend = async (value: string) => {
    if (!value.trim()) return
    if (!conversationStore.activeConversation()) {
      conversationStore.create()
    }
    await chatStore.sendMessage(value.trim())
  }

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text)
    message.success('已复制到剪贴板')
  }

  // ⭐ Fix 1 + Fix 2: ThoughtChain 嵌入气泡 footer + Bubble typing 打字机
  const bubbleItems = messages.map((msg, i) => {
    const isLast = i === messages.length - 1
    const isUser = msg.role === 'user'

    if (isUser) {
      return {
        key: msg.id,
        role: 'user',
        content: msg.content,
        placement: 'end' as const,
      }
    }

    // assistant header: 角色名 + 角色徽章
    const intentFromStep = thinkingSteps[0]?.data?.intent as string | undefined
    const header = (
      <Space size={6} align="center">
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: 24,
            height: 24,
            borderRadius: '50%',
            background: 'var(--brand)',
            color: '#fff',
            fontSize: 12,
            fontWeight: 600,
          }}
        >
          {currentRole.badge}
        </span>
        <span style={{ color: 'var(--text-primary)', fontSize: 13, fontWeight: 500 }}>
          {currentRole.name}
        </span>
        {intentFromStep && INTENT_LABEL[intentFromStep] && (
          <Tag color={INTENT_COLOR[intentFromStep]} style={{ margin: 0, fontSize: 11 }}>
            {INTENT_LABEL[intentFromStep]}
          </Tag>
        )}
      </Space>
    )

    // footer: ThoughtChain + 安全声明 + 反馈按钮
    const showFooter = isLast && (thoughtItems.length > 0 || isStreaming)
    const footer = showFooter ? (
      <div style={{ marginTop: 12 }}>
        {thoughtItems.length > 0 ? (
          <ThoughtChain items={thoughtItems} collapsible size="small" />
        ) : (
          <div
            style={{
              color: 'var(--text-tertiary)',
              fontSize: 13,
              padding: '4px 0',
            }}
          >
            正在分析您的问题…
          </div>
        )}
        {!isStreaming && msg.content && (
          <>
            <div
              style={{
                marginTop: 12,
                paddingTop: 12,
                borderTop: '1px solid var(--border-subtle)',
                fontSize: 12,
                color: 'var(--text-tertiary)',
              }}
            >
              以上信息仅供参考，以最新技术文档为准。
            </div>
            {/* 反馈工具栏 (悬停显示, 简洁) */}
            <div
              style={{
                marginTop: 8,
                display: 'flex',
                gap: 4,
              }}
            >
              <Tooltip title="复制">
                <Button
                  type="text"
                  size="small"
                  icon={<CopyOutlined />}
                  onClick={() => handleCopy(msg.content)}
                />
              </Tooltip>
              <Tooltip title="有帮助">
                <Button
                  type="text"
                  size="small"
                  icon={<LikeOutlined />}
                  onClick={async () => {
                    try {
                      await submitFeedback(msg.id, 'up')
                      message.success('感谢反馈')
                    } catch {
                      message.error('反馈失败')
                    }
                  }}
                />
              </Tooltip>
              <Tooltip title="没帮助">
                <Button
                  type="text"
                  size="small"
                  icon={<DislikeOutlined />}
                  onClick={async () => {
                    try {
                      await submitFeedback(msg.id, 'down')
                      message.info('反馈已记录')
                    } catch {
                      message.error('反馈失败')
                    }
                  }}
                />
              </Tooltip>
              <Tooltip title="重新生成">
                <Button
                  type="text"
                  size="small"
                  icon={<ReloadOutlined />}
                  onClick={() => message.info('重新生成中…')}
                />
              </Tooltip>
            </div>
          </>
        )}
      </div>
    ) : undefined

    return {
      key: msg.id,
      role: 'ai',
      content: msg.content || undefined,
      placement: 'start' as const,
      header,
      footer,
      variant: 'filled' as const,
    }
  })

  // 空状态: Welcome + 4 个 Prompts 快捷入口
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
        <div style={{ padding: '0 24px 24px', maxWidth: 800, margin: '0 auto', width: '100%' }}>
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
        <div style={{ padding: '0 24px 24px', maxWidth: 800, margin: '0 auto', width: '100%' }}>
          <Sender
            placeholder="输入您的问题..."
            onSubmit={handleSend}
            loading={isStreaming}
          />
        </div>
      </div>
    )
  }

  // 有消息: 气泡流 + 快捷追问 + 输入框
  return (
    <div ref={scrollRef} style={{ height: '100%', overflow: 'auto', background: 'var(--bg-app)' }}>
      <div
        style={{
          maxWidth: 760,
          margin: '0 auto',
          padding: '24px 24px 8px',
        }}
      >
        <Bubble.List
          items={bubbleItems}
          roles={{
            ai: {
              messageRender: (content: any) => (
                <div className="markdown-body">
                  <XMarkdown>{String(content ?? '')}</XMarkdown>
                </div>
              ),
              // ⭐ Phase 1: 重新启用 Bubble typing 打字机 (x-markdown 与 typing 协同)
              typing: { step: 2, interval: 30 } as any,
            },
          }}
        />

        {/* Phase 4: 保留 Prompts 作追问 (v1.6.1 无 Suggest, 后续 v2 升级时切换) */}
        {!isStreaming && FOLLOW_UP_PROMPTS.length > 0 && (
          <div style={{ marginTop: 16, marginLeft: 56 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12, marginBottom: 8, display: 'block' }}>
              继续提问
            </Typography.Text>
            <Prompts
              items={FOLLOW_UP_PROMPTS}
              onItemClick={(info) => handleSend(String(info.data?.label ?? ''))}
            />
          </div>
        )}
      </div>

      {/* 输入框 (底部固定 + backdrop-blur 半透明, Hybrid UI 悬浮感) */}
      <div
        style={{
          maxWidth: 760,
          margin: '0 auto',
          padding: '12px 24px 24px',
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
          loading={isStreaming}
        />
      </div>
    </div>
  )
}
