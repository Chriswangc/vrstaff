/**
 * App.tsx — 根组件（三视图：智能对话 / 知识库 / 知识图谱）
 *
 * Sider 顶部图标菜单切换视图；Sider 下方按视图渲染对应侧栏内容：
 *   chat  → 会话列表
 *   docs  → 导入统计
 *   graph → 节点类型图例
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
  const { isStreaming, currentRole, lastSafetyEvent } = chatStore

  // chat 视图初始化
  useEffect(() => {
    conversationStore.loadFromServer()
  }, [])

  // docs 视图初始化
  useEffect(() => {
    if (view === 'docs') documentsStore.fetchDocuments()
  }, [view])

  useEffect(() => {
    if (lastSafetyEvent?.disclaimer) setShowCompliance(true)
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

  const handleSend = async (message: string) => {
    setShowCompliance(false)
    await chatStore.sendMessage(message)
  }

  const activeMessages =
    conversationStore.conversations.find(
      (c) => c.id === conversationStore.activeConversationId
    )?.messages || []

  // docs 侧栏统计
  const docs = documentsStore.documents
  const totalChunks = docs.reduce((s, d) => s + d.chunk_count, 0)
  const totalEntities = docs.reduce((s, d) => s + d.entity_count, 0)

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider width={260} style={{ background: '#fff', borderRight: '1px solid #e2e8f0' }}>
        {/* 视图切换菜单 */}
        <div style={{
          display: 'flex', padding: '12px 12px 8px', gap: 4,
          borderBottom: '1px solid #f1f5f9',
        }}>
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              onClick={() => setView(item.key)}
              style={{
                flex: 1, display: 'flex', flexDirection: 'column',
                alignItems: 'center', gap: 3,
                padding: '8px 0', borderRadius: 8,
                border: '1px solid transparent',
                background: view === item.key ? '#eff6ff' : 'transparent',
                borderColor: view === item.key ? '#bfdbfe' : 'transparent',
                color: view === item.key ? '#2563eb' : '#64748b',
                cursor: 'pointer', transition: 'all 0.15s',
              }}
            >
              <span style={{ fontSize: 17 }}>{item.icon}</span>
              <span style={{ fontSize: 11, fontWeight: 500 }}>{item.label}</span>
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
          <div style={{ padding: 16 }}>
            <div style={{ fontSize: 11, color: '#94a3b8', fontWeight: 500, marginBottom: 12 }}>
              导入统计
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ padding: 12, background: '#f8fafc', borderRadius: 8 }}>
                <div style={{ fontSize: 22, fontWeight: 700, color: '#2563eb' }}>{docs.length}</div>
                <div style={{ fontSize: 12, color: '#64748b' }}>已导入文档</div>
              </div>
              <div style={{ padding: 12, background: '#f8fafc', borderRadius: 8 }}>
                <div style={{ fontSize: 22, fontWeight: 700, color: '#059669' }}>{totalChunks}</div>
                <div style={{ fontSize: 12, color: '#64748b' }}>向量分块（可检索）</div>
              </div>
              <div style={{ padding: 12, background: '#f8fafc', borderRadius: 8 }}>
                <div style={{ fontSize: 22, fontWeight: 700, color: '#db2777' }}>{totalEntities}</div>
                <div style={{ fontSize: 12, color: '#64748b' }}>图谱实体（LLM 抽取）</div>
              </div>
            </div>
          </div>
        )}

        {view === 'graph' && (
          <div style={{ padding: 16 }}>
            <div style={{ fontSize: 11, color: '#94a3b8', fontWeight: 500, marginBottom: 12 }}>
              节点类型图例
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {Object.entries(LABEL_NAMES).map(([label, name]) => (
                <div key={label} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                  <span style={{
                    width: 12, height: 12, borderRadius: '50%',
                    background: LABEL_COLORS[label] || '#94a3b8',
                    flexShrink: 0,
                  }} />
                  <span style={{ color: '#334155' }}>{name}</span>
                  <span style={{ color: '#cbd5e1', fontSize: 11, marginLeft: 'auto' }}>{label}</span>
                </div>
              ))}
            </div>
            <div style={{
              marginTop: 16, padding: 10, fontSize: 12,
              color: '#94a3b8', background: '#f8fafc', borderRadius: 8,
            }}>
              滚轮缩放 · 拖拽平移 · 点击节点查看详情
            </div>
          </div>
        )}
      </Sider>

      <Layout>
        {view === 'chat' && (
          <>
            {/* 顶部品牌栏 */}
            <div style={{
              display: 'flex', alignItems: 'center', justifyContent: 'space-between',
              padding: '10px 20px', background: '#fff',
              borderBottom: '1px solid #e2e8f0', flexShrink: 0,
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
                <div style={{ width: 7, height: 7, borderRadius: '50%', background: '#059669' }} />
              </div>
            </div>

            <Content style={{ display: 'flex', flexDirection: 'column', background: '#f1f5f9', overflow: 'hidden' }}>
              <ChatWindow messages={activeMessages} onSuggestionClick={handleSend} />
              <ComplianceNotice visible={showCompliance} onTransfer={() => handleSend('转人工')} />
              <ChatInput disabled={isStreaming} onSend={handleSend} />
            </Content>
          </>
        )}

        {view === 'docs' && (
          <Content style={{ background: '#f1f5f9', overflow: 'hidden' }}>
            <DocumentManager />
          </Content>
        )}

        {view === 'graph' && (
          <Content style={{ background: '#fff', overflow: 'hidden' }}>
            <GraphView />
          </Content>
        )}
      </Layout>
    </Layout>
  )
}