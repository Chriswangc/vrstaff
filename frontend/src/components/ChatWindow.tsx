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

import { useRef, useEffect, useMemo, useState, useCallback, memo } from 'react'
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
  CopyOutlined,
  CheckOutlined,
  RedoOutlined,
  LikeOutlined,
  LikeFilled,
  DislikeOutlined,
  DislikeFilled,
  EditOutlined,
  LinkOutlined,
  ExportOutlined,
} from '@ant-design/icons'
import { useConversationStore, type Message } from '../stores/conversation'
import { useChatStore, type ThinkingStep, type SourceItem } from '../stores/chat'
import { useNavigationStore } from '../stores/navigation'
import { useProfileStore } from '../stores/profile'
import { useWorkforceStore } from '../stores/workforce'
import { resolveEmptyState } from './chatEmptyState'
import { submitFeedback } from '../api/chat'
import { ThinkingProcess } from './ThinkingProcess'
import TraceRail from './TraceRail'
import { EmployeeActivityBar } from './EmployeeActivityBar'
import { TransferHandoff } from './TransferHandoff'

// ⚠️ 这里曾有一张写死的 `SUGGESTIONS` 表（4 条里 3 条是故障排查），以及
//   欢迎语 description 里手写的意图清单。两者都是**领域文案**，现由
//   DomainProfile 经 GET /api/profile 下发（见 stores/profile.ts）。
//   重新加本地兜底常量 = 把刚消灭的第二真相源请回来：后端换域后界面仍在
//   说旧领域的话，而接口一切正常、没有任何报错。
//   取不到就不渲染（见下方空态分支）—— 少一块引导比说错话好。

// ⚠️ 原来这里还有 INTENT_LABEL / INTENT_COLOR 两张意图映射表, 供消息上方的
//   彩色 <Tag> 使用。那块已被 TraceRail 接管 —— 它的弱化 tint 直接读
//   tokens.css 的语义色, 不再需要一张组件本地的颜色表。
//   留着它们等于留一份"意图→颜色"的第二真相源: 后端加一个 intent,
//   这张表不会跟着更新, 颜色就会静默落到 default。

// 检索来源的技术标签 → 用户可读名称。
// ⚠️ 之前直接把后端的 "bm25"/"doc"/"graph" 原样显示, 用户看到的是
//   实现细节而非"这是从哪找来的", 引用溯源失去了意义。
const SOURCE_LABEL: Record<string, string> = {
  vector: '向量检索',
  doc: '导入文档',
  bm25: '关键词检索',
  graph: '知识图谱',
  weknora: 'WeKnora',
}

// 布局 token (Linear × Notion 文档风)
// ⚠️ chatMaxWidth 走 CSS var (tokens.css --chat-max-width, 1080px):
//   原先是这里硬编码 1080, 而 tokens.css 里另有一个同名 token 写成 760px
//   却无人读取 —— 两处真相源各说各话。现已统一到 token, 改宽度只改一处。
const LAYOUT = {
  avatarSize: 32,
  avatarGap: 12,           // 头像与内容的间距
  messageGap: 28,          // 消息之间的垂直呼吸
  chatMaxWidth: 'var(--chat-max-width)', // 主区域总宽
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
// ⭐ 引用来源面板 (Phase 4/5 溯源闭环) — 作为链路带展开态的下半段
//   与步骤详情共用一个容器, 中间以 1px 细线分隔 (见 TraceRail 的取舍 2)。
//   来源可点击 → 跳转到知识库对应文档 (2026-09)。
//   FAQ / 图谱 / 外部源没有 doc_id, 渲染为纯文本 (不可点),
//   避免"点了没反应"的假链接。
// ============================================================
function SourcesPanel({ sources }: { sources: SourceItem[] }) {
  const jumpToDocument = useNavigationStore((s) => s.jumpToDocument)
  if (!sources.length) return null
  return (
    <div className="sources-panel">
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
      {sources.map((s, i) => {
        const clickable = !!s.docId
        return (
          <div
            key={i}
            className="citation-chip"
            role={clickable ? 'button' : undefined}
            tabIndex={clickable ? 0 : undefined}
            title={clickable ? `查看文档：${s.title}` : undefined}
            onClick={clickable ? () => jumpToDocument(s.docId!, 'docs', true) : undefined}
            onKeyDown={
              clickable
                ? (e) => {
                    // ⭐ 键盘可达: role="button" 不配键盘处理等于假按钮,
                    //   Tab 能选中但 Enter 没反应。
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      // ⭐ 第三个参数: 从"引用来源"点进来时直接开预览 ——
                      //   用户的意图是看这份文档的内容, 不是先落到列表页
                      //   再自己找那一行再点一次。
                      jumpToDocument(s.docId!, 'docs', true)
                    }
                  }
                : undefined
            }
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '4px 0',
              fontSize: 12,
              color: 'var(--text-secondary)',
              cursor: clickable ? 'pointer' : 'default',
              borderRadius: 4,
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
            {clickable && (
              <ExportOutlined
                style={{ fontSize: 11, color: 'var(--brand)', flexShrink: 0 }}
              />
            )}
            {s.source && (
              <span style={{ color: 'var(--text-tertiary)', fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {SOURCE_LABEL[s.source] ?? s.source}
              </span>
            )}
            <Tag
              color={s.score >= 0.6 ? 'green' : s.score > 0 ? 'orange' : 'default'}
              style={{ margin: '0 0 0 auto', fontSize: 10, lineHeight: '16px', padding: '0 6px', flexShrink: 0 }}
            >
              {s.score > 0 ? `相关度 ${s.score.toFixed(2)}` : '来源'}
            </Tag>
          </div>
        )
      })}
    </div>
  )
}

// 稳定的空数组常量 —— selector 在"没有会话"时若返回字面量 [] ,
// 每次渲染都是新引用, Zustand 的 Object.is 判定为"已变化", 会引发
// 无限重渲染循环。用模块级常量兜底。
const EMPTY_MESSAGES: Message[] = []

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
export default function ChatWindow({ employeeId }: { employeeId?: string }) {
  const scrollRef = useRef<HTMLDivElement>(null)
  // 可控钉底 (Phase 5): 用户上滚阅读历史时解除自动跟随, 滚回底部恢复
  const stickToBottomRef = useRef(true)

  // ⭐⭐ 打字机性能关键: **只订阅当前会话的消息列表**, 不订阅整个 store。
  //
  //   原来写的是 `useConversationStore()` —— 无 selector, 等于订阅**全部**
  //   state, 于是任何字段变化都让本组件重渲染。流式期间 appendToLastMessage
  //   每来一个 token 就 set 一次 → 每 token 重渲染整棵消息树, 且每次都要
  //   重跑 messages.map(renderMessageRow)。
  //
  //   ⚠️ 这条订阅能生效的前提是 appendToLastMessage 用**不可变更新**
  //   (新 messages 数组), 而不是原地 push —— 原地改的话 selector 返回的
  //   引用不变, Zustand 的 Object.is 比较会认为"没变", 打字机反而不动了。
  //   已在 conversation.ts 里改成不可变写法。
  const messages = useConversationStore((s) => {
    const conv = s.conversations.find((c) => c.id === s.activeConversationId)
    return conv?.messages ?? EMPTY_MESSAGES
  })

  // ⚠️ 与上面同一条纪律, 当时漏掉了这一处:
  //   `useChatStore()` 无 selector = 订阅**全部** state。流式期间
  //   thinkingSteps 每来一个 step 就变一次, 于是本组件被整棵重渲染
  //   (renderMessageRow 全量重跑)。逐字段订阅后, 只有真正用到的
  //   字段变化才会触发重渲染。
  const isStreaming = useChatStore((s) => s.isStreaming)
  const thinkingSteps = useChatStore((s) => s.thinkingSteps)
  // ⭐ 动态单行"正在思考" — 节点刚开始跑时出现, 跑完由 step 事件清空
  const thinkingNow = useChatStore((s) => s.thinkingNow)
  const currentRole = useChatStore((s) => s.currentRole)
  const sources = useChatStore((s) => s.sources)
  // ⭐ 转人工状态 (后端 safety 触发时下发) — 存在时用转交卡片替代常规角色展示,
  //   避免出现"角色显示知识管家、正文却说已转交"的错位
  const transfer = useChatStore((s) => s.transfer)
  // 动作是稳定引用, 用 getState() 按需取, 不必订阅 (见 handleSend 的注释)
  const stopGeneration = useChatStore((s) => s.stopGeneration)

  // 空态领域文案 (后端下发, 详见 stores/profile.ts 的失败语义)
  // ⚠️ 只订阅这两个字段, 不订阅 loaded —— 加载完成与否由它们的值本身表达
  //   (null / 空数组 = 没有内容), 少一个状态源就少一处能写错的地方。
  const domainWelcome = useProfileStore((s) => s.welcome)
  const domainSuggestions = useProfileStore((s) => s.suggestions)

  // ⭐ 员工工作台的空态必须说**这位员工**的话, 不能沿用 IT 域的领域文案。
  //   否则打开「财务专员」的对话框, 欢迎语写着"知识查询 · 业务流程 ·
  //   故障排查", 推荐词是"支付网关有哪些核心功能?" —— 与用户报的
  //   "问她能干什么, 她答我是企业内部知识库助手" 是同一个形态:
  //   通用人设盖住了岗位身份。员工身份既然已经传进来了(见 employeeId),
  //   空态就没什么理由再假装这是个通用问答框。
  const employee = useWorkforceStore(
    useCallback((s) => (employeeId ? s.employees.find((e) => e.employee_id === employeeId) : undefined), [employeeId]),
  )
  const empty = resolveEmptyState(employee, domainWelcome, domainSuggestions)
  const welcome = empty.welcome
  // 岗位职责转成可点的推荐词; 缺了就留空, 而不是回落领域推荐词(见 chatEmptyState.ts)
  const suggestions = empty.suggestions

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
    // ⚠️ 这里刻意**不订阅** conversationStore/chatStore: create/truncateFrom/
    //   sendMessage 都是稳定引用的动作, 订阅整个 store 会让打字机每个 token
    //   都重渲染本组件 (见上面 selector 的注释)。需要动作时按需 getState() 取即可。
    const convActions = useConversationStore.getState()
    if (!convActions.activeConversation()) {
      convActions.create()
    }
    await useChatStore.getState().sendMessage(value.trim(), { employeeId })
  }

  // 重新生成 (Phase 5 截断式): 删除"目标用户消息及其后"的全部本地消息,
  // 再重发该用户消息 — 修复旧实现"追加式重发"重复污染上下文的缺陷
  const handleRegenerate = (aiMsg: Message) => {
    if (isStreaming) return
    const idx = messages.findIndex((m) => m.id === aiMsg.id)
    for (let i = idx - 1; i >= 0; i--) {
      if (messages[i].role === 'user') {
        const userContent = messages[i].content
        useConversationStore.getState().truncateFrom(messages[i].id)
        void useChatStore.getState().sendMessage(userContent, { employeeId })
        return
      }
    }
  }

  // 编辑用户消息 (Phase 5): 截断该消息及其后 → 以新内容重发
  const handleEditMessage = (userMsg: Message, newContent: string) => {
    if (isStreaming || !newContent.trim()) return
    useConversationStore.getState().truncateFrom(userMsg.id)
    void useChatStore.getState().sendMessage(newContent.trim(), { employeeId })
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
  // ⭐ 意图中文名由**后端下发**（DomainProfile → chat.py → SSE step.data），
  //   链路带与思考徽标读同一个值。此前两处各查自己的 INTENT_LABEL 表，
  //   而它们对 troubleshoot 给出不同中文（"排障" / "故障排查"）——
  //   同一屏上两个面板对同一个意图显示不同名字。
  const intentLabelFromStep = thinkingSteps[0]?.data?.intent_label as string | undefined
    // ⭐ 链路带是**常驻**的 (不是"思考时才出现") ——
    //   它承载的不只是"正在想什么", 还有"这个答案已经经过了哪些环节",
    //   那部分信息在生成结束后依然有价值。所以条件比旧的 showThinking 宽:
    //   只要这一轮产生过步骤, 或正在流式, 就显示轨道。
    //   刻意**不**排除"已有正文": 回答写完了, 链路带恰恰是用户最想回看的东西。
    const showTraceRail = thinkingSteps.length > 0 || isStreaming

    const avatar = (
      <Avatar
        size={LAYOUT.avatarSize}
        style={{
          background: isUser ? 'var(--bg-active)' : 'var(--brand)',
          /* 实心品牌面上的字色走全站唯一 off-white (与 main.tsx 的
             colorTextLightSolid=#F5F5F5 同源), 不用纯白 #fff */
          color: isUser ? 'var(--text-secondary)' : 'var(--text-primary)',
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
          {/* ⭐ 员工动态条: 受理人 / 正在调用的工具 / 动作流水 / 等审批横幅。
              ⚠️ 必须挂 isLast —— 同 trace rail 的理由: 这些都是**本轮**的
                 瞬时态, 挂到每条历史消息上会让整段历史都长出"等审批"。
              ⚠️ 在链路带**之上**: 先让人看见"谁在干活、卡在哪", 再看推理细节。 */}
          {isLast && <EmployeeActivityBar />}

          {/* ⭐ 转交动画: 位于链路带之上、正文之下, 是"正在进行的状态" */}
          {isLast && transfer && <TransferHandoff transfer={transfer} />}

          {/* ⭐ Agent 链路带 (签名元素) —— 角色身份 + 拓扑 + 决策详情 + 引用来源
              全部收进这一个常驻元素。
              ⚠️ 两处都必须挂 isLast: renderMessageRow 对**整个会话**调用,
                  而 steps/transfer/sources 都是全局 store 状态(只在发消息/切会话时清)。
                  不加 isLast 的话, 一次转人工会让历史每一条 AI 消息都长出
                  一张转交卡片 + 一整条链路, 并把整段历史的角色名抹掉。
              ⚠️ 布局不变量: 链路带是滚动区内的**普通流元素**, 不引入
                  sticky/absolute/transform 层 —— 否则会重新触发
                  "输入框跟着内容弹跳" 那个 bug (见下方 flex 兄弟节点注释)。 */}
          {isLast && !transfer && showTraceRail && (
            <TraceRail
              steps={thinkingSteps}
              isStreaming={isStreaming}
              thinkingNow={thinkingNow}
              role={currentRole}
              sources={sources}
              intent={intentFromStep}
              intentLabel={intentLabelFromStep}
            >
              {/* 展开态上半段: 决策详情 (意图分布 / 派单 / 门控 / 护栏) */}
              <ThinkingProcess
                steps={thinkingSteps}
                mode="static"
                isStreaming={isStreaming}
                thinkingNow={thinkingNow}
              />
              {/* 展开态下半段: 引用来源 (TraceRail 负责中间的细线分隔) */}
              <SourcesPanel sources={sources} />
            </TraceRail>
          )}

          {/* 宽文档式回答: memo 化 — 流式时历史消息不重渲染 */}
          <MemoMarkdown content={String(msg.content ?? '')} />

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
  // ⚠️ 与"有消息"分支保持同一套布局不变量: 滚动区与输入框是**兄弟节点**。
  //   这里输入框虽不在滚动区里, 但整个容器是 overflow:auto 的滚动容器,
  //   Welcome 居中块一旦高于视口, 输入框就会被一起推走 —— 同样"弹上去"。
  if (messages.length === 0) {
    return (
      <div
        style={{
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          minHeight: 0,
        }}
      >
        <div
          ref={scrollRef}
          style={{
            flex: 1,
            minHeight: 0,
            overflow: 'auto',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          {/* ⭐ 空态展示区整段条件渲染
              文案取不到（未加载 / 后端不可达）时这里什么都不渲染, 只留下
              下面的输入框 —— 用户仍可正常手打提问。
              刻意**不**给 title/description 兜底: 那是领域文案, 兜底值会在
              换域后继续说旧领域的话, 而接口 200 一切正常。 */}
          {welcome && (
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
                title={welcome.title}
                description={welcome.description}
                style={{ maxWidth: 560 }}
              />
            </div>
          )}
          {suggestions.length > 0 && (
            <div style={{ padding: '0 24px 16px', maxWidth: LAYOUT.chatMaxWidth, margin: '0 auto', width: '100%' }}>
              <Prompts
                items={suggestions}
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
          )}
        </div>
        <div
          style={{
            flexShrink: 0,
            padding: '12px 24px 20px',
            maxWidth: LAYOUT.chatMaxWidth,
            width: '100%',
            margin: '0 auto',
            // ⭐ 与"有消息"分支保持同一套处理(不透明画布色 + 上方渐隐),
            //   否则用户一进新会话, 输入框就从"融入"跳回"贴了个组件上去"。
            background: 'var(--bg-app)',
            position: 'relative',
          }}
        >
          <div
            aria-hidden="true"
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              bottom: '100%',
              height: 24,
              pointerEvents: 'none',
              background:
                'linear-gradient(to bottom, rgba(10, 10, 10, 0) 0%, var(--bg-app) 100%)',
            }}
          />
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
  // ⭐ 布局不变量: **滚动区与输入框必须是兄弟节点**, 靠 flex 分隔,
  //   输入框放在滚动区**外面**。
  //
  //   原来输入框是滚动容器的最后一个子元素 + position:sticky; bottom:0。
  //   sticky 是相对**滚动视口**计算的, 而它又是最后一个子元素 ——
  //   于是流式输出把内容撑高时, 它的锚点不断重算, 输入框会跟着"弹上去"
  //   再落回来。表现为: AI 正在回答, 输入框却上下跳, 正在打的字差点点错位置。
  //
  //   改成 flex column (flex:1 + minHeight:0 的滚动区 / flexShrink:0 的输入框) 后,
  //   输入框根本不在滚动流里, 位置由布局一次算定, 永远钉死。
  //   ⚠️ `minHeight: 0` 不能省: flex 子项默认 min-height:auto,
  //   不加它滚动区不会被压缩, 内容一多就撑破容器、外层跟着长高。
  return (
    <div
      style={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        minHeight: 0,
      }}
    >
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        style={{
          flex: 1,
          minHeight: 0,
          overflow: 'auto',
          overflowAnchor: 'none',
        }}
      >
        <div
          style={{
            maxWidth: LAYOUT.chatMaxWidth,
            margin: '0 auto',
            padding: '24px 24px 12px',
          }}
        >
          {messages.map((msg, i) => renderMessageRow(msg, i === messages.length - 1))}
        </div>
      </div>

      {/* 输入框 — 固定在底部, 不参与滚动

          ⭐ 背景为什么是"不透明画布色 + 上方渐隐"而不是玻璃拟态:
            旧写法是 `--bg-glass`(半透明) + blur(12px) + 一条 borderTop。
            在吸光黑画布(#0A0A0A)上, 那条半透明带会读成一块**独立灰板**,
            硬边框又把它和画布切开 —— 视觉上是"贴了个输入框组件上去",
            而不是"对话区自己长出来的输入区"。

            现在: 输入区与画布**同色不透明**(接缝彻底消失), 上方加一条
            渐隐遮罩让滚动内容溶进去, 而不是被一刀切断。
            同时保留 iOS 安全区内边距。 */}
      <div
        style={{
          flexShrink: 0,
          maxWidth: LAYOUT.chatMaxWidth,
          width: '100%',
          margin: '0 auto',
          padding: '12px 24px 20px',
          // 与 --bg-app 同色 = 视觉上无缝; 不用半透明是为了在暗底上不产生色阶
          background: 'var(--bg-app)',
          position: 'relative',
        }}
      >
        {/* 渐隐遮罩: 让上方滚动内容溶进输入区, 取代硬边框 */}
        <div
          aria-hidden="true"
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: '100%',
            height: 24,
            pointerEvents: 'none',
            background:
              'linear-gradient(to bottom, rgba(10, 10, 10, 0) 0%, var(--bg-app) 100%)',
          }}
        />
        {!isStreaming && FOLLOW_UP_PROMPTS.length > 0 && (
          <div style={{ marginBottom: 10 }}>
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
