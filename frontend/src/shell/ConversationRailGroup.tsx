/**
 * ============================================================
 * shell/ConversationRailGroup.tsx — 左栏「会话」分组
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑。会话历史从对话页的左栏**搬进**应用左栏 ——
 * 知识库模块的主画布只剩对话 (SPEC §3.2)。
 *
 * ⭐ 会话列表本体仍是 X `Conversations` (D0 X-First 纪律): 这里只做挂载点,
 *   列表、分组、重命名菜单都还在 Sidebar 里, 不重写第二份。
 *
 * ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P0-3): **折叠态只出一个图标按钮**。
 *   此前折叠态(64px)仍然把整个 Sidebar 塞进左栏 ⇒ 「新建会话」按钮(块级
 *   100% 宽)与搜索框(输入框)都被 64px 宽的栏裁掉 ⇒ **左栏内溢出元素
 *   ≥ 14 个** (设计侧实测), 折叠态根本没法用。
 *   ⇒ 折叠态: 列表**不渲染**, 只留一枚图标按钮 (带 aria-label);
 *     点它 = 展开左栏 (列表随即出现)。
 *   ⚠️ 为什么是「展开左栏」而不是「开抽屉」:
 *     设计侧把「会话列表抽屉化」单列为 **P2-4** (需裁定: 抽屉 kind 要不要
 *     加第 6 种 / 绕不绕开 resolveNavigation) ⇒ 本批**不做**那个决定,
 *     只先把折叠态的溢出消灭掉 (P0-3 的验收口径是「溢出元素数 = 0」+
 *     「图标按钮有 aria-label」)。
 */

import { MessageOutlined } from '@ant-design/icons'
import Sidebar from '../components/Sidebar'
import { RailItem } from './RailGroup'
import { useConversationStore } from '../stores/conversation'
import { useChatStore } from '../stores/chat'

interface Props {
  /** 折叠态 ⇒ 只出图标按钮, 不渲染会话列表本体 */
  collapsed: boolean
  /**
   * 分组标题 (来自 views.ts 的 RAIL_GROUPS) —— 折叠态那枚图标按钮的
   * **可访问名**取自它 ⇒ 文案仍然只有 views.ts 一份出处。
   */
  groupTitle: string
  /** 点图标按钮 ⇒ 展开左栏 (折叠态装不下列表, 只能把人带回展开态) */
  onExpand?: () => void
  /**
   * ⭐ 2026-12-15: 会话列表住在左栏「会话」分组里（设置页 / 本体等非对话
   *   画布上它仍可见）—— 选中或新建会话后需要切回知识问答画布，
   *   否则用户看不到对话本体。
   */
  onOpened?: () => void
}

export default function ConversationRailGroup({
  collapsed,
  groupTitle,
  onExpand,
  onOpened,
}: Props) {
  const conversations = useConversationStore((s) => s.conversations)
  const activeId = useConversationStore((s) => s.activeConversationId)
  const convActions = useConversationStore.getState()

  if (collapsed) {
    return (
      <RailItem
        collapsed
        label={groupTitle}
        icon={<MessageOutlined />}
        onClick={() => onExpand?.()}
        testId="rail-conversations-collapsed"
      />
    )
  }

  return (
    <Sidebar
      embedded
      conversations={conversations}
      activeId={activeId}
      onSelect={(id) => {
        // ⭐⭐⭐ 8-V: 切走前**中止正在跑的流** (D1)。
        //   不中止的两个后果:
        //     · 这一轮的 token 会落到**新选中会话**的最后一条消息上
        //       (内容污染 + 旧会话丢答案) —— 落点已按 convId 归属修好,
        //       但流还在跑这件事本身仍然是错的;
        //     · 界面上**新会话**会显示"正在生成"(isStreaming 是全局的) ⇒ 说谎。
        //   ⇒ 切走 = 明确放弃这一轮 ⇒ 中止它是唯一诚实的语义。
        useChatStore.getState().abortOnSwitch()
        convActions.setActive(id)
        convActions.fetchMessages(id)
        useChatStore.getState().resetTransient()
        onOpened?.()
      }}
      onCreate={() => {
        // ⭐ 8-V: 新建同理 —— 上一轮还在跑的话, 新会话会顶着"正在生成"。
        useChatStore.getState().abortOnSwitch()
        convActions.create()
        useChatStore.getState().resetTransient()
        onOpened?.()
      }}
      onDelete={(id) => {
        // ⭐⭐⭐ 8-V: 删掉**正在生成**的那条会话 ⇒ 必须先中止它的流。
        //   不中止的话: 流跑完时后端会往这条会话**落库** ⇒ 被删的会话在库里
        //   又回来了(复活成 user_id=NULL 的孤儿, 属主再也删不掉它)。
        //   ⇒ 前端先中止(不再落库), 后端也有"落库前查存在性"兜底(D2)。
        if (id === activeId) {
          useChatStore.getState().abortOnSwitch()
        }
        convActions.remove(id)
        useChatStore.getState().resetTransient()
      }}
      onRename={(id, title) => convActions.rename(id, title)}
      onPin={(id, pinned) => convActions.setPinned(id, pinned)}
    />
  )
}
