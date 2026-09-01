/**
 * App.tsx — 根组件（企业知识库智能助手工作台）
 *
 * Layout: Layout.Sider(对话历史) + Layout(品牌栏 + 对话区 + 输入区)
 */

import { useEffect, useState } from 'react'
import { Layout } from 'antd'
import { useConversationStore } from './stores/conversation'
import { useChatStore } from './stores/chat'
import Sidebar from './components/Sidebar'
import ChatWindow from './components/ChatWindow'
import ChatInput from './components/ChatInput'
import ComplianceNotice from './components/ComplianceNotice'

const { Sider, Content } = Layout

export default function App() {
  const conversationStore = useConversationStore()
  const chatStore = useChatStore()
  const [showCompliance, setShowCompliance] = useState(false)

  const { conversations, activeConversationId } = conversationStore
  const { isStreaming, currentRole, lastSafetyEvent } = chatStore

  // 启动时加载历史对话
  useEffect(() => {
    conversationStore.loadFromServer()
  }, [])

  // 安全事件 → 显示合规提示
  useEffect(() => {
    if (lastSafetyEvent?.disclaimer) {
      setShowCompliance(true)
    }
  }, [lastSafetyEvent])

  const handleSelect = (id: string) => {
    chatStore.resetThinking()
    setShowCompliance(false)
    conversationStore.setActive(id)
    conversationStore.fetchMessages(id)
  }

  const handleCreate = () => {
    chatStore.resetThinking()
    setShowCompliance(false)
    conversationStore.create()
  }

  const handleDelete = async (id: string) => {
    await conversationStore.remove(id)
  }

  const handleSend = async (message: string) => {
    setShowCompliance(false)
    await chatStore.sendMessage(message)
  }

  const handleSuggestion = (q: string) => {
    handleSend(q)
  }

  const activeMessages = conversationStore.conversations.find(
    (c) => c.id === conversationStore.activeConversationId
  )?.messages || []

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider width={260} style={{ background: '#fff', borderRight: '1px solid #e2e8f0' }}>
        <Sidebar
          conversations={conversations}
          activeId={activeConversationId}
          onSelect={handleSelect}
          onCreate={handleCreate}
          onDelete={handleDelete}
        />
      </Sider>

      <Layout>
        {/* 顶部品牌栏 */}
        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '10px 20px',
          background: '#fff',
          borderBottom: '1px solid #e2e8f0',
          flexShrink: 0,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <div style={{
              width: 34, height: 34, borderRadius: 8,
              background: 'linear-gradient(135deg, #2563eb, #1e40af)',
              color: '#fff', fontSize: 16, fontWeight: 700,
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}>知</div>
            <div>
              <div style={{ fontSize: 14, fontWeight: 600, color: '#1e293b', lineHeight: 1.3 }}>
                企业知识库智能助手
              </div>
              <div style={{ fontSize: 11, color: '#94a3b8' }}>内部技术知识服务平台</div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 12, color: '#94a3b8' }}>当前为您服务</span>
            <div style={{
              width: 22, height: 22, borderRadius: 6,
              background: currentRole.color, color: '#fff',
              fontSize: 12, fontWeight: 600,
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}>{currentRole.badge}</div>
            <span style={{ fontSize: 13, fontWeight: 500, color: '#334155' }}>{currentRole.name}</span>
            <div style={{
              width: 7, height: 7, borderRadius: '50%', background: '#059669',
            }} />
          </div>
        </div>

        {/* 对话区 */}
        <Content style={{ display: 'flex', flexDirection: 'column', background: '#f1f5f9', overflow: 'hidden' }}>
          <ChatWindow
            messages={activeMessages}
            onSuggestionClick={handleSuggestion}
          />

          <ComplianceNotice
            visible={showCompliance}
            onTransfer={() => handleSend('转人工')}
          />

          <ChatInput disabled={isStreaming} onSend={handleSend} />
        </Content>
      </Layout>
    </Layout>
  )
}