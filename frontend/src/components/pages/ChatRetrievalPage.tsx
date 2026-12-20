/**
 * ============================================================
 * ChatRetrievalPage.tsx — 知识库模块的默认主画布 (知识问答)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC §3.2 / US-2)。
 *
 * ⭐⭐ 2026-12-15 布局调整:
 *   知识库模式只保留本页作为一级页面；页面上方的「检索配置」工具条
 *   随其余入口一起移进设置页 (设置 → 知识与检索 → 检索配置)。
 *   主画布回到纯对话本体：滚动区 + 输入框。
 *
 * ⭐ 对话本体仍是 ChatWindow (滚动区与输入框是兄弟节点, sticky composer 不变量)。
 */

import ChatWindow from '../ChatWindow'
import ConversationListPanel from '../ConversationListPanel'

export default function ChatRetrievalPage() {
  return (
    <div className="chat-retrieval-page">
      <aside className="chat-retrieval-conversations">
        <ConversationListPanel />
      </aside>
      <div className="chat-retrieval-chat-body">
        <ChatWindow />
      </div>
    </div>
  )
}
