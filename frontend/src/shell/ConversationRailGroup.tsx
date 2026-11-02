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
 */

import Sidebar from '../components/Sidebar'
import { useConversationStore } from '../stores/conversation'
import { useChatStore } from '../stores/chat'

export default function ConversationRailGroup() {
  const conversations = useConversationStore((s) => s.conversations)
  const activeId = useConversationStore((s) => s.activeConversationId)
  const convActions = useConversationStore.getState()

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
      }}
      onCreate={() => {
        // ⭐ 8-V: 新建同理 —— 上一轮还在跑的话, 新会话会顶着"正在生成"。
        useChatStore.getState().abortOnSwitch()
        convActions.create()
        useChatStore.getState().resetTransient()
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
    />
  )
}
