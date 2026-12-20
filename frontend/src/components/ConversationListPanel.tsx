/**
 * components/ConversationListPanel.tsx — AI 工作台内部的会话列表
 *
 * 会话选择、新建、删除前先中止在飞回答，避免旧流污染新会话。
 */

import Sidebar from './Sidebar'
import { useConversationStore } from '../stores/conversation'
import { useChatStore } from '../stores/chat'

export default function ConversationListPanel() {
  const conversations = useConversationStore((s) => s.conversations)
  const activeId = useConversationStore((s) => s.activeConversationId)
  const convActions = useConversationStore.getState()

  return (
    <Sidebar
      conversations={conversations}
      activeId={activeId}
      onSelect={(id) => {
        useChatStore.getState().abortOnSwitch()
        convActions.setActive(id)
        convActions.fetchMessages(id)
        useChatStore.getState().resetTransient()
      }}
      onCreate={() => {
        useChatStore.getState().abortOnSwitch()
        convActions.create()
        useChatStore.getState().resetTransient()
      }}
      onDelete={(id) => {
        if (id === activeId) useChatStore.getState().abortOnSwitch()
        convActions.remove(id)
        useChatStore.getState().resetTransient()
      }}
      onRename={(id, title) => convActions.rename(id, title)}
      onPin={(id, pinned) => convActions.setPinned(id, pinned)}
    />
  )
}
