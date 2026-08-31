<template>
  <!--
  ================================================================
  App.vue — 根组件（企业客服工作台布局）
  ================================================================
  结构:
    左侧: 对话历史侧边栏
    右侧: 顶部品牌栏（当前服务角色指示） + 对话区 + 输入区
  ================================================================
  -->
  <div class="app-container">
    <!-- 对话历史侧边栏 -->
    <Sidebar
      :conversations="conversationStore.conversations"
      :active-id="conversationStore.activeConversationId"
      @select="selectConversation"
      @create="createConversation"
      @delete="deleteConversation"
    />

    <!-- 主区域 -->
    <div class="main-area">
      <!-- 顶部品牌栏 -->
      <header class="top-bar">
        <div class="brand">
          <span class="brand-logo">保</span>
          <div class="brand-text">
            <span class="brand-name">保险智能客服中心</span>
            <span class="brand-sub">保险服务平台</span>
          </div>
        </div>

        <!-- 当前服务角色 -->
        <div class="serving-info">
          <span class="serving-label">当前为您服务</span>
          <span class="serving-role" :style="{ background: chatStore.currentRole.color }">
            {{ chatStore.currentRole.badge }}
          </span>
          <span class="serving-name">{{ chatStore.currentRole.name }}</span>
          <span class="online-dot" />
        </div>
      </header>

      <!-- 对话窗口 -->
      <ChatWindow
        :messages="conversationStore.activeMessages"
        @suggestion-click="sendMessage"
      />

      <!-- 合规提示 -->
      <ComplianceNotice
        :visible="showComplianceNotice"
        @transfer="requestTransfer"
      />

      <!-- 输入区 -->
      <ChatInput :disabled="chatStore.isStreaming" @send="sendMessage" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, onMounted } from 'vue'
import { useConversationStore } from './stores/conversation'
import { useChatStore } from './stores/chat'
import Sidebar from './components/Sidebar.vue'
import ChatWindow from './components/ChatWindow.vue'
import ChatInput from './components/ChatInput.vue'
import ComplianceNotice from './components/ComplianceNotice.vue'

const conversationStore = useConversationStore()
const chatStore = useChatStore()
const showComplianceNotice = ref(false)

// 安全事件到达时展示合规提示条
watch(
  () => chatStore.lastSafetyEvent,
  (event) => {
    if (event?.disclaimer) {
      showComplianceNotice.value = true
    }
  },
)

function selectConversation(id: string) {
  chatStore.resetThinking()
  showComplianceNotice.value = false
  conversationStore.setActive(id)
  conversationStore.fetchMessages(id)
}

function createConversation() {
  chatStore.resetThinking()
  showComplianceNotice.value = false
  conversationStore.create()
}

function deleteConversation(id: string) {
  conversationStore.remove(id)
}

async function sendMessage(message: string) {
  showComplianceNotice.value = false
  await chatStore.sendMessage(message)
}

function requestTransfer() {
  sendMessage('转人工')
}

// 启动时从后端加载历史对话（后端不可用时自动降级本地模式）
onMounted(() => {
  conversationStore.loadFromServer()
})
</script>

<style scoped>
.app-container {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: #f1f5f9;
  min-width: 0;
}

/* 顶部品牌栏 */
.top-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 20px;
  background: white;
  border-bottom: 1px solid #e2e8f0;
  flex-shrink: 0;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
}

.brand-logo {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: linear-gradient(135deg, #2563eb, #1e40af);
  color: white;
  font-size: 14px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  letter-spacing: -0.5px;
}

.brand-text {
  display: flex;
  flex-direction: column;
}

.brand-name {
  font-size: 14px;
  font-weight: 600;
  color: #1e293b;
  line-height: 1.3;
}

.brand-sub {
  font-size: 11px;
  color: #94a3b8;
}

/* 当前服务角色 */
.serving-info {
  display: flex;
  align-items: center;
  gap: 8px;
}

.serving-label {
  font-size: 12px;
  color: #94a3b8;
}

.serving-role {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  color: white;
  font-size: 12px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
}

.serving-name {
  font-size: 13px;
  font-weight: 500;
  color: #334155;
}

.online-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #059669;
  margin-left: 4px;
}

.online-dot::after {
  content: '';
  display: block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: rgba(5, 150, 105, 0.4);
  animation: ripple 2s ease-out infinite;
}

@keyframes ripple {
  0% { transform: scale(1); opacity: 1; }
  100% { transform: scale(2.5); opacity: 0; }
}
</style>