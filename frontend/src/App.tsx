/**
 * App.tsx — 根组件（三视图：对话 / 知识库 / 知识图谱）
 *
 * v2 去 AI 感: 品牌栏纯文字、无角色徽章、无渐变 Logo
 */

import { useEffect, useState } from 'react'
import { Layout } from 'antd'
import {
  MessageOutlined,
  FileTextOutlined,
  NodeIndexOutlined,
} from '@ant-design/icons'
import { useConversationStore } from './stores/conversation'
import { useChatStore } from './stores/chat'
import { useDocumentsStore } from './stores/documents'
import Sidebar from './components/Sidebar'
import ChatWindow from './components/ChatWindow'
import ChatInput from './components/ChatInput'
import ComplianceNotice from './components/ComplianceNotice'
import DocumentManager from './components/DocumentManager'
import GraphView from './components/GraphView'
import { LABEL_COLORS, LABEL_NAMES } from './components/GraphView'

const { Sider, Content } = Layout

type View = 'chat' | 'docs' | 'graph'

const NAV_ITEMS: { key: View; icon: React.ReactNode; label: string }[] = [
  { key: 'chat', icon: <MessageOutlined />, label: '对话' },
  { key: 'docs', icon: <FileTextOutlined />, label: '知识库' },
  { key: 'graph', icon: <NodeIndexOutlined />, label: '图谱' },
]

export default function App() {
  const [view, setView] = useState<View>('chat')
  const [showCompliance, setShowCompliance] = useState(false)

  const conversationStore = useConversationStore()
  const chatStore = useChatStore()
  const documentsStore = useDocumentsStore()

  const { conversations, activeConversationId } = conversationStore
  const { isStreaming, thinkingSteps, isThinking, lastSafetyEvent } = chatStore

  useEffect(() => { conversationStore.loadFromServer() }, [])
  useEffect(() => { if (view === 'docs') documentsStore.fetchDocuments() }, [view])
  useEffect(() => { if (lastSafetyEvent?.disclaimer) setShowCompliance(true) }, [lastSafetyEvent])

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

  const handleSend = async (message: string) => {
    setShowCompliance(false)
    await chatStore.sendMessage(message)
  }

  const activeMessages = conversationStore.conversations.find(
    (c) => c.id === conversationStore.activeConversationId
  )?.messages || []

  const docs = documentsStore.documents
  const totalChunks = docs.reduce((s, d) => s + d.chunk_count, 0)
  const totalEntities = docs.reduce((s, d) => s + d.entity_count, 0)

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider width={260} style={{ background: 'var(--color-bg)', borderRight: '1px solid var(--color-border)' }}>
        {/* 视图切换菜单 */}
        <div style={{
          display: 'flex', padding: '12px 12px 8px', gap: 4,
          borderBottom: '1px solid var(--color-border-light)',
        }}>
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              onClick={() => setView(item.key)}
              style={{
                flex: 1, display: 'flex', flexDirection: 'column',
                alignItems: 'center', gap: 3, padding: '8px 0',
                borderRadius: 'var(--radius-lg)', border: '1px solid transparent',
                background: view === item.key ? 'var(--color-bg-section)' : 'transparent',
                borderColor: view === item.key ? 'var(--color-border)' : 'transparent',
                color: view === item.key ? 'var(--color-primary)' : 'var(--color-text-secondary)',
                cursor: 'pointer', transition: 'all 0.2s ease',
              }}
            >
              <span style={{ fontSize: 17 }}>{item.icon}</span>
              <span style={{ fontSize: 'var(--font-size-micro)', fontWeight: 500 }}>{item.label}</span>
            </button>
          ))}
        </div>

        {/* 视图对应的侧栏内容 */}
        {view === 'chat' && (
          <Sidebar
            conversations={conversations}
            activeId={activeConversationId}
            onSelect={handleSelect}
            onCreate={handleCreate}
            onDelete={(id) => conversationStore.remove(id)}
          />
        )}

        {view === 'docs' && (
          <div style={{ padding: 'var(--space-lg)' }}>
            <div style={{ fontSize: 'var(--font-size-micro)', color: 'var(--color-text-tertiary)', fontWeight: 500, marginBottom: 'var(--space-md)' }}>
              导入统计
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ padding: 'var(--space-md)', background: 'var(--color-bg-section)', borderRadius: 'var(--radius-lg)' }}>
                <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--color-text)' }}>{docs.length}</div>
                <div style={{ fontSize: 'var(--font-size-caption)', color: 'var(--color-text-secondary)' }}>已导入文档</div>
              </div>
              <div style={{ padding: 'var(--space-md)', background: 'var(--color-bg-section)', borderRadius: 'var(--radius-lg)' }}>
                <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--color-text)' }}>{totalChunks}</div>
                <div style={{ fontSize: 'var(--font-size-caption)', color: 'var(--color-text-secondary)' }}>向量分块（可检索）</div>
              </div>
              <div style={{ padding: 'var(--space-md)', background: 'var(--color-bg-section)', borderRadius: 'var(--radius-lg)' }}>
                <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--color-text)' }}>{totalEntities}</div>
                <div style={{ fontSize: 'var(--font-size-caption)', color: 'var(--color-text-secondary)' }}>图谱实体（LLM 抽取）</div>
              </div>
            </div>
          </div>
        )}

        {view === 'graph' && (
          <div style={{ padding: 'var(--space-lg)' }}>
            <div style={{ fontSize: 'var(--font-size-micro)', color: 'var(--color-text-tertiary)', fontWeight: 500, marginBottom: 'var(--space-md)' }}>
              节点类型
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {Object.entries(LABEL_NAMES).map(([label, name]) => (
                <div key={label} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 'var(--font-size-caption)' }}>
                  <span style={{
                    width: 10, height: 10, borderRadius: 2, background: LABEL_COLORS[label] || 'var(--color-text-tertiary)', flexShrink: 0,
                  }} />
                  <span style={{ color: 'var(--color-text)' }}>{name}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </Sider>

      <Layout>
        {view === 'chat' && (
          <>
            {/* 极简顶栏 */}
            <div style={{
              display: 'flex', alignItems: 'center', justifyContent: 'space-between',
              height: 48, padding: '0 var(--space-2xl)', background: 'var(--color-bg)',
              borderBottom: '1px solid var(--color-border)', flexShrink: 0,
            }}>
              <span style={{ fontSize: 'var(--font-size-h2)', fontWeight: 600, color: 'var(--color-text)' }}>VRstaff</span>
              <div style={{
                width: 32, height: 32, borderRadius: '50%', background: 'var(--color-primary)',
                color: '#fff', fontSize: 14, fontWeight: 600,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
              }}>V</div>
            </div>

            <Content style={{ display: 'flex', flexDirection: 'column', background: 'var(--color-bg-section)', overflow: 'hidden' }}>
              <ChatWindow messages={activeMessages} onSuggestionClick={handleSend} />
              <ComplianceNotice visible={showCompliance} onTransfer={() => handleSend('转人工')} />
              <ChatInput disabled={isStreaming} onSend={handleSend} />
            </Content>
          </>
        )}

        {view === 'docs' && (
          <Content style={{ background: 'var(--color-bg-section)', overflow: 'hidden' }}>
            <DocumentManager />
          </Content>
        )}

        {view === 'graph' && (
          <Content style={{ background: 'var(--color-bg)', overflow: 'hidden' }}>
            <GraphView />
          </Content>
        )}
      </Layout>
    </Layout>
  )
}