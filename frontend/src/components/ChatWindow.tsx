/**
 * ChatWindow.tsx — 对话主区域 (AntD X Bubble.List 外壳 · AI 宽文档式回答)
 *
 * v5 重构要点 (SPEC antd-x-restyle-spec Phase 4, D4 边界):
 *   - 消息列表迁回 `Bubble.List` 组件外壳: placement / variant / avatar /
 *     header / footer 槽位全部走 X 组件, roles 按角色配置一次, items 只喂数据
 *   - ⚠️ **typing 禁用**: 我们有自己的 rAF streamBuffer (stores/streamBuffer.ts),
 *     开 Bubble typing = 双打字机; 且实测 1.6.1 Bubble.js:79 的 typing 样式类
 *     条件是 `isTyping && !loading && !messageRender && !customSuffix` ——
 *     带 messageRender 时样式类不生效但 useTypedEffect 照跑 (双重缓冲)。
 *   - 自建行为零损失 (D4 不许动清单): 滚动容器 + 可控钉底 (<60px 判定)、
 *     rAF streamBuffer、MemoMarkdown、用户消息编辑卡片、停止/截断重发/反馈
 *   - AI = borderless 保持透明底宽文档; 用户 = filled 保持浅色卡
 *   - header 槽: 员工动态条 / 转交动画 / TraceRail (签名元素, 自建保留)
 *   - footer 槽: MessageActions (复制/重发/反馈) / 编辑入口
 */

import { useRef, useEffect, useMemo, useState, useCallback, memo } from 'react'
import {
  Welcome,
  Sender,
  Prompts,
  Bubble,
  type PromptsProps,
} from '@ant-design/x'
// BubbleDataType / RolesType 未从包根 re-export, 从模块路径取
// (1.6.1 的 index.d.ts 只导出 BubbleProps)
import type { BubbleDataType, RolesType } from '@ant-design/x/es/bubble/BubbleList'
import { Avatar, Space, Button, Tooltip, Input, App as AntApp } from 'antd'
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
  ExclamationCircleOutlined,
  InfoCircleOutlined,
  ProfileOutlined,
} from '@ant-design/icons'
import { useConversationStore, type Message } from '../stores/conversation'
import { useChatStore, type ThinkingStep, type SourceItem } from '../stores/chat'
import TraceRunDrawer from './TraceRunDrawer'
import { useNavigationStore } from '../stores/navigation'
import { useProfileStore } from '../stores/profile'
import { useWorkforceStore } from '../stores/workforce'
import { resolveEmptyState } from './chatEmptyState'
import SemanticTag from './SemanticTag'
import { WelcomeGlyph } from './BrandMark'
import CodeBlock from './CodeBlock'
import { relevanceTone } from '../theme/semantic'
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
  messageGap: 28,          // 消息之间的垂直呼吸 (Bubble.List 的 gap)
  chatMaxWidth: 'var(--chat-max-width)', // 主区域总宽
  contentMaxWidth: 920,    // AI 宽文档内容最大宽 (去气泡后放大)
  userMaxWidth: 720,       // 用户消息卡片最大宽
  // ⚠️ 圆角必须走 token: 锐利预算的上限是 4px, 这里曾硬写 8 (破口)。
  borderRadius: 'var(--radius-lg)',
}

// ============================================================
// Bubble roles — 按角色配置一次, items 只喂数据 (D4)
// ============================================================
// ⚠️ roles 是模块级常量: messageRender 的函数引用稳定, Bubble 内部的
//   useMemo 不会因身份变化反复重建。样式全走 token (语义色见 theme/semantic.ts)。

// AI: borderless = 透明底宽文档式 (与自绘时代的视觉一致)
const AI_CONTENT_STYLE = {
  padding: 0,
  background: 'transparent',
  maxWidth: LAYOUT.contentMaxWidth,
}

// 用户: filled + 受控样式 = 浅色卡 (品牌弱底 + 发丝边)
const USER_CONTENT_STYLE = {
  background: 'var(--brand-soft)',
  border: '1px solid var(--brand-soft-hover)',
  borderRadius: LAYOUT.borderRadius,
  padding: '12px 16px',
  color: 'var(--text-primary)',
  fontSize: 'var(--text-md)',
  lineHeight: 1.6,
  wordBreak: 'break-word' as const,
  maxWidth: LAYOUT.userMaxWidth,
}

// 编辑中的用户消息卡片: 底色换成中性表面 (与编辑态语义一致)
const USER_EDITING_CONTENT_STYLE = {
  ...USER_CONTENT_STYLE,
  // ⚠️ 浅色主题下"中性表面"是 bg-hover (白卡上的一层浅灰),
  //   bg-subtle 现在是白 —— 白卡再涂白等于没涂。
  background: 'var(--bg-hover)',
  padding: 10,
}

const BUBBLE_ROLES: RolesType = {
  ai: {
    placement: 'start',
    // ⚠️ typing 必须禁用 (见文件头注释) —— 这里**没有** typing prop 是刻意的
    variant: 'borderless',
    avatar: (
      <Avatar
        size={LAYOUT.avatarSize}
        style={{
          background: 'var(--brand)',
          /* 实心品牌面上的字色走全站唯一 off-white (与 main.tsx 的
             colorTextLightSolid=#F5F5F5 同源), 不用纯白 #fff */
          color: 'var(--text-primary)',
          flexShrink: 0,
        }}
        icon={<RobotOutlined />}
      />
    ),
    messageRender: (content: unknown) => <MemoMarkdown content={String(content ?? '')} />,
    styles: {
      content: AI_CONTENT_STYLE,
      // header/footer 与内容同宽 (TraceRail / MessageActions 不铺满整行)
      header: { marginBottom: 0, maxWidth: LAYOUT.contentMaxWidth },
      footer: { marginTop: 0, maxWidth: LAYOUT.contentMaxWidth },
    },
  },
  user: {
    placement: 'end',
    variant: 'filled',
    avatar: (
      <Avatar
        size={LAYOUT.avatarSize}
        style={{
          background: 'var(--bg-active)',
          color: 'var(--text-secondary)',
          flexShrink: 0,
        }}
        icon={<UserOutlined />}
      />
    ),
    styles: {
      content: USER_CONTENT_STYLE,
      // 编辑入口行贴近卡片 (Bubble footer 默认 marginTop 12 太空)
      footer: { marginTop: 4 },
    },
  },
}

// ============================================================
// AI 回答底部操作按钮 (复制 / 重新生成 / 点赞 / 点踩) — Bubble footer 槽
// ============================================================
function MessageActions({
  msg,
  isLast,
  onRegenerate,
  onOpenTrace,
}: {
  msg: Message
  isLast: boolean
  onRegenerate: () => void
  /** 打开「本次运行 trace」抽屉 (B-6) */
  onOpenTrace: () => void
}) {
  // ⭐ message 必须从上下文取: 静态 import 的 message 不挂 AntApp 主题/层级
  //   上下文 (全站唯一一个不走的, SPEC Phase 5-5)
  const { message } = AntApp.useApp()
  const [feedback, setFeedback] = useState<'up' | 'down' | null>(null)
  const [copied, setCopied] = useState(false)
  // ⭐ 本轮 run_id (B-6): 后端 done 事件下发 → 「查看 trace」入口的数据源
  const runId = useChatStore((s) => s.runId)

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

      {/* ⭐ 「查看本次 trace」入口 (2026-10-22, B-6)。
          只在**最后一条**且本轮有 run_id 时出现 ——
          run_id 来自后端 done 事件, 没有它就查不到 span, 与其给个点不动的
          按钮, 不如不给。排障时能看到"这一轮到底跑了哪些节点、各花多久"。*/}
      {isLast && runId ? (
        <Tooltip title="查看本次运行 trace（节点 / LLM / 工具耗时）">
          <Button
            type="text"
            size="small"
            icon={<ProfileOutlined />}
            onClick={onOpenTrace}
            style={btnStyle}
          >
            查看 trace
          </Button>
        </Tooltip>
      ) : null}

      <span
        style={{
          marginLeft: 'auto',
          fontSize: 'var(--text-xs)',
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
function SourcesPanel({ sources, hidden }: { sources: SourceItem[]; hidden?: number }) {
  const jumpToDocument = useNavigationStore((s) => s.jumpToDocument)
  if (!sources.length) return null
  return (
    <div className="sources-panel">
      <div
        style={{
          fontSize: 'var(--text-xs)',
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
            key={s.index ?? i}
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
              fontSize: 'var(--text-sm)',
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
                fontSize: 'var(--text-xs)',
              }}
            >
              {/* ⭐ 2026-10-22 (缺陷 A-4): 渲染**后端给的编号**,
                  不用数组下标 i+1。
                  此前面板自己编号 → 答案引用 [7] 时面板上只有 [1]..[5],
                  用户点不到依据。后端缺 index 时**不渲染编号**而不是编一个。*/}
              {typeof s.index === 'number' ? `[${s.index}]` : ''}
            </span>
            <span style={{ fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {s.title}
            </span>
            {clickable && (
              <ExportOutlined
                style={{ fontSize: 'var(--text-xs)', color: 'var(--brand)', flexShrink: 0 }}
              />
            )}
            {s.source && (
              <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {SOURCE_LABEL[s.source] ?? s.source}
              </span>
            )}
            <SemanticTag
              tone={relevanceTone(s.score)}
              style={{ margin: '0 0 0 auto', fontSize: 'var(--text-xs)', lineHeight: '16px', padding: '0 6px', flexShrink: 0 }}
            >
              {s.score > 0 ? `相关度 ${s.score.toFixed(2)}` : '来源'}
            </SemanticTag>
          </div>
        )
      })}
      {/* ⭐ 截断必须**显式告知** (2026-10-22): 只显示 5 条却不说"还有 N 条",
          用户会以为那就是全部证据 —— 而"白召回"本身是一个质量信号。*/}
      {hidden && hidden > 0 ? (
        <div
          style={{
            fontSize: 'var(--text-xs)',
            color: 'var(--text-tertiary)',
            paddingTop: 4,
          }}
        >
          还有 {hidden} 条未展示
        </div>
      ) : null}
    </div>
  )
}

// 稳定的空数组常量 —— selector 在"没有会话"时若返回字面量 [] ,
// 每次渲染都是新引用, Zustand 的 Object.is 判定为"已变化", 会引发
// 无限重渲染循环。用模块级常量兜底。
const EMPTY_MESSAGES: Message[] = []

// memo 化的 Markdown 块 (Phase 5 性能): 流式时只有最后一条消息变化,
// memo 让历史消息的 markdown 跳过重渲染 (每 token 全列表重渲染的根治)
// ⭐ 在 Bubble.List 下同样承重: roles.messageRender 每 tick 都会生成新的
//   MemoMarkdown element, React.memo 靠 content 不变跳过 XMarkdown 重解析。
const MemoMarkdown = memo(function MemoMarkdown({ content }: { content: string }) {
  return (
    <div className="markdown-body" style={{ color: 'var(--text-primary)' }}>
      {/* 自定义 pre: 代码块复制按钮 (规范「反馈｜结果展示」), 见 CodeBlock.tsx */}
      <XMarkdown components={{ pre: CodeBlock }}>{String(content ?? '')}</XMarkdown>
    </div>
  )
})

// ============================================================
// 主组件 — Bubble.List 外壳 + 自建滚动/钉底/缓冲 (D4 边界)
// ============================================================
export default function ChatWindow({ employeeId }: { employeeId?: string }) {
  const scrollRef = useRef<HTMLDivElement>(null)
  // 可控钉底 (Phase 5): 用户上滚阅读历史时解除自动跟随, 滚回底部恢复
  const stickToBottomRef = useRef(true)

  // ⭐⭐ 打字机性能关键: **只订阅当前会话的消息列表**, 不订阅整个 store。
  //
  //   原来写的是 `useConversationStore()` —— 无 selector, 等于订阅**全部**
  //   state, 于是任何字段变化都让本组件重渲染。流式期间 appendToLastMessage
  //   每来一个 token 就 set 一次 → 每 token 重渲染整棵消息树。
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
  //   thinkingSteps 每来一个 step 就变一次, 于是本组件被整棵重渲染。
  //   逐字段订阅后, 只有真正用到的字段变化才会触发重渲染。
  const isStreaming = useChatStore((s) => s.isStreaming)
  const thinkingSteps = useChatStore((s) => s.thinkingSteps)
  // ⭐ 动态单行"正在思考" — 节点刚开始跑时出现, 跑完由 step 事件清空
  const thinkingNow = useChatStore((s) => s.thinkingNow)
  const currentRole = useChatStore((s) => s.currentRole)
  const sources = useChatStore((s) => s.sources)
  // ⭐ 被截断未展示的来源条数 (2026-10-22, A-4): 面板要显式告知用户
  const sourcesHidden = useChatStore((s) => s.sourcesHidden)
  // ⭐ 本轮 run_id (2026-10-22, B-6): 「查看本次 trace」入口的数据源
  const runId = useChatStore((s) => s.runId)
  // ⭐ 转人工状态 (后端 safety 触发时下发) — 存在时用转交卡片替代常规角色展示,
  //   避免出现"角色显示知识管家、正文却说已转交"的错位
  const transfer = useChatStore((s) => s.transfer)
  // ⭐ 异常/终止态 (规范「确认｜生成过程」: 失败醒目不刺激 + 重试;
  //   终止后保留已生成内容并清晰提示当前状态) — 驱动底部状态横幅
  const chatError = useChatStore((s) => s.error)
  const stopNotice = useChatStore((s) => s.stopNotice)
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
  //   "问她能干什么, 她答我是企业内部知识库助手" 是同一个形态。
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
  // ⭐ 「本次运行 trace」抽屉开关 (2026-10-22, B-6)
  const [traceOpen, setTraceOpen] = useState(false)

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

  // 状态横幅的"重新生成": 找引发本轮的最后一条用户消息, 截断重发
  // (与 handleRegenerate 同一截断语义, 但入口是横幅而不是消息按钮)
  const handleRetryFromBanner = () => {
    if (isStreaming) return
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === 'user') {
        useConversationStore.getState().truncateFrom(messages[i].id)
        void useChatStore.getState().sendMessage(messages[i].content, { employeeId })
        return
      }
    }
  }

  const FOLLOW_UP_PROMPTS: PromptsProps['items'] = useMemo(() => {
    if (!lastContent || isStreaming) return []
    return [
      { key: 'fu1', label: '展开详细配置示例' },
      { key: 'fu2', label: '相关文档链接' },
      { key: 'fu3', label: '总结要点' },
    ]
  }, [lastContent, isStreaming])

  // ============================================================
  // Bubble.List items — 数据映射 (D4: items 只喂数据, 外壳在 roles)
  // ============================================================
  // 链路带是**常驻**的 (不是"思考时才出现"): 只要这一轮产生过步骤, 或正在
  // 流式, 就显示轨道。刻意**不**排除"已有正文"。
  const showTraceRail = thinkingSteps.length > 0 || isStreaming
  // ⭐ 意图/标签由**后端下发**（DomainProfile → chat.py → SSE step.data）
  const intentFromStep = thinkingSteps[0]?.data?.intent as string | undefined
  const intentLabelFromStep = thinkingSteps[0]?.data?.intent_label as string | undefined

  const bubbleItems: BubbleDataType[] = useMemo(() => {
    return messages.map((msg, i) => {
      const isLast = i === messages.length - 1

      // ---------- 用户消息 ----------
      if (msg.role === 'user') {
        const editing = editingId === msg.id
        return {
          key: msg.id,
          role: 'user',
          // 编辑中把内容换成编辑卡片, 并整体换掉 content 样式
          // (⚠️ useListData 是浅合并: item.styles 会整体替换 role.styles,
          //  所以这里必须带全量 content 样式, 不能只写差异)
          content: editing ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, minWidth: 260 }}>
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
            msg.content
          ),
          ...(editing ? { styles: { content: USER_EDITING_CONTENT_STYLE } } : {}),
          // 编辑入口: 仅最后一条用户消息且非流式中 (编辑 = 截断重发)
          ...(isLast && !isStreaming && !editing
            ? {
                footer: (
                  <Button
                    type="text"
                    size="small"
                    icon={<EditOutlined />}
                    style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)', padding: '0 4px', height: 20 }}
                    onClick={() => {
                      setEditingId(msg.id)
                      setEditingText(msg.content)
                    }}
                  >
                    编辑
                  </Button>
                ),
              }
            : {}),
        }
      }

      // ---------- AI 消息 ----------
      // header 槽 (仅最后一条): 员工动态条 → 转交动画 → 链路带。
      // ⚠️ 这些都是**本轮**的瞬时态 (steps/transfer/sources 是全局 store 状态,
      //   只在发消息/切会话时清), 挂到每条历史消息上会让整段历史都长出
      //   "等审批"和转交卡片。
      const header = isLast ? (
        <>
          <EmployeeActivityBar />
          {transfer ? (
            <TransferHandoff transfer={transfer} />
          ) : (
            showTraceRail && (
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
                <SourcesPanel sources={sources} hidden={sourcesHidden} />
              </TraceRail>
            )
          )}
        </>
      ) : undefined

      return {
        key: msg.id,
        role: 'ai',
        content: msg.content,
        ...(header ? { header } : {}),
        // 操作按钮: 流式结束后展示 (Bubble footer 槽)
        ...(msg.content && !isStreaming
          ? {
              footer: (
                <MessageActions
                  msg={msg}
                  isLast={isLast}
                  onRegenerate={() => handleRegenerate(msg)}
                  onOpenTrace={() => setTraceOpen(true)}
                />
              ),
            }
          : {}),
        // 空占位 (assistant 已建、token 未到): 压掉 content 的 minHeight,
        // 否则 Bubble 会渲染一个 40px 的空气泡条
        ...(!msg.content ? { styles: { content: { ...AI_CONTENT_STYLE, minHeight: 0 } } } : {}),
      }
    })
    // ⚠️ 依赖刻意最小化: 这批状态变化必然伴随 messages/thinkingSteps 变化,
    //   重复列入只会多跑几次 map (与旧行为一致), 不列会读到过期闭包。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages, editingId, editingText, isStreaming, transfer, showTraceRail, thinkingSteps, thinkingNow, currentRole, sources, intentFromStep, intentLabelFromStep])

  // 空状态
  // ⚠️ 与"有消息"分支保持同一套布局不变量: 滚动区与输入框是**兄弟节点**。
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
              // ⭐ 可观测性锚点(不是"为测试而加"): 浏览器级回归(frontend/e2e)
              //   需要在**渲染后**断言"空态说的是这位员工的话"。此前纯函数测试
              //   与 API E2E 都看不见这一段 —— §D 身份漂移事故正是从这里漏过去的。
              //   命名与既有的 employee-card-* / employee-activity 保持同一族。
              data-testid="chat-empty-welcome"
              style={{
                flex: 1,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                padding: '24px',
              }}
            >
              <Welcome
                icon={<WelcomeGlyph />}
                title={welcome.title}
                description={welcome.description}
                style={{ maxWidth: 560 }}
              />
            </div>
          )}
          {suggestions.length > 0 && (
            <div
              // 同上: 浏览器级回归要能断言"推荐词来自 duties、不是别家领域"。
              data-testid="chat-empty-suggestions"
              style={{ padding: '0 24px 16px', maxWidth: LAYOUT.chatMaxWidth, margin: '0 auto', width: '100%' }}>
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
          {/* 渐隐遮罩 (同下方的有消息分支: color-mix 防裸 transparent 灰边) */}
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
                'linear-gradient(to bottom, color-mix(in srgb, var(--bg-app) 0%, transparent) 0%, var(--bg-app) 100%)',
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

  // 有消息 — Bubble.List (X 组件外壳) + 自建滚动/钉底
  // ⭐ 布局不变量: **滚动区与输入框必须是兄弟节点**, 靠 flex 分隔,
  //   输入框放在滚动区**外面** (sticky 锚点重算会让输入框"弹上去", 见
  //   旧版注释)。滚动与钉底逻辑一行不动 —— Bubble.List 只是渲染层。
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
          {/* ⚠️ autoScroll=false: 钉底由自建的 stickToBottom (<60px 判定) 负责,
              Bubble.List 内置 autoScroll 操作的是它自己的滚动容器, 双方叠加
              会出现"上翻后又被拉回底"的争夺 */}
          <Bubble.List
            items={bubbleItems}
            roles={BUBBLE_ROLES}
            autoScroll={false}
            style={{ gap: LAYOUT.messageGap, overflowY: 'visible' }}
          />
        </div>
      </div>

      {/* ⭐ 状态横幅 (规范「确认｜生成过程」异常态): 失败/终止时保留已生成内容,
          用一条横幅说清当前状态并给重试出口 —— "醒目但不刺激":
          错误用 danger 弱底, 停止用中性弱底 (停止不是错误, 不该染红)。
          放在滚动区与输入框之间 (flexShrink:0 兄弟节点), 永远可见不随内容滚动。 */}
      {!isStreaming && (chatError || stopNotice) && (
        <div
          role="alert"
          data-testid="chat-status-banner"
          style={{
            flexShrink: 0,
            maxWidth: LAYOUT.chatMaxWidth,
            width: '100%',
            margin: '0 auto',
            padding: '8px 24px',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            background: chatError
              ? 'color-mix(in srgb, var(--danger) 10%, transparent)'
              : 'var(--bg-hover)',
            borderTop: '1px solid var(--border-subtle)',
            fontSize: 'var(--text-sm)',
            color: 'var(--text-secondary)',
          }}
        >
          {chatError ? (
            <ExclamationCircleOutlined style={{ color: 'var(--danger)', flexShrink: 0 }} />
          ) : (
            <InfoCircleOutlined style={{ color: 'var(--brand-text)', flexShrink: 0 }} />
          )}
          <span style={{ flex: 1, minWidth: 0 }}>
            {chatError ? `生成失败：${chatError}` : '已停止生成，已生成的内容已保留。'}
          </span>
          <Button size="small" icon={<RedoOutlined />} onClick={handleRetryFromBanner}>
            重新生成
          </Button>
        </div>
      )}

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
          {/* 渐隐遮罩: 让上方滚动内容溶进输入区, 取代硬边框。
              ⚠️ 首段用 color-mix(var(--bg-app) 0%, transparent) 而不是裸
              transparent —— 裸 transparent 是 rgba(0,0,0,0), 渐变插值
              途经黑色会出现一圈灰边; 同色 0% 混合保证整条插值路径都在
              画布色相上。色值唯一出处仍是 var(--bg-app)。 */}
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
                'linear-gradient(to bottom, color-mix(in srgb, var(--bg-app) 0%, transparent) 0%, var(--bg-app) 100%)',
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

      {/* ⭐ 「本次运行 trace」抽屉 (2026-10-22, B-6)
          run_id 来自后端 done 事件 —— 此前后端从不下发它, 于是
          /api/traces/{run_id} 这个端点虽然一直存在, 却没有任何消费者:
          库里明明按 run 存着 span, 前端却查不到。*/}
      <TraceRunDrawer
        runId={runId || ''}
        open={traceOpen}
        onClose={() => setTraceOpen(false)}
      />
    </div>
  )
}
