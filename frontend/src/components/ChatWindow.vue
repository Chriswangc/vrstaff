<template>
  <!--
  ================================================================
  ChatWindow.vue — 对话主区域
  ================================================================
  布局: 思考过程面板（流式时显示） + 消息列表 + 空状态引导
  ================================================================
  -->
  <div class="chat-window" ref="scrollContainer">
    <!-- 空状态 -->
    <div v-if="messages.length === 0" class="empty-state">
      <div class="empty-brand">保</div>
      <h2>保险智能客服中心</h2>
      <p>产品咨询 · 理赔服务 · 保单查询 · 条款解读</p>
      <div class="suggestions">
        <button
          v-for="q in suggestions"
          :key="q"
          class="suggestion-chip"
          @click="$emit('suggestion-click', q)"
        >
          {{ q }}
        </button>
      </div>
    </div>

    <!-- 消息列表 -->
    <div v-else class="message-list">
 <!-- 思考过程（流式思考阶段显示在最新消息上方） -->
      <ThinkingProcess
        v-if="chatStore.isThinking || chatStore.thinkingSteps.length > 0"
        :steps="chatStore.thinkingSteps"
        :is-thinking="chatStore.isThinking"
      />

      <MessageBubble
        v-for="(msg, i) in messages"
        :key="msg.id"
        :message="msg"
        :role="msg.role === 'assistant' ? chatStore.currentRole : { name: '我', badge: '我', color: '#475569' }"
        :is-streaming="chatStore.isStreaming && i === messages.length - 1 && msg.role === 'assistant'"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick } from 'vue'
import { useChatStore } from '../stores/chat'
import type { Message } from '../stores/conversation'
import MessageBubble from './MessageBubble.vue'
import ThinkingProcess from './ThinkingProcess.vue'

const props = defineProps<{
  messages: Message[]
}>()

defineEmits<{
  'suggestion-click': [question: string]
}>()

const chatStore = useChatStore()
const scrollContainer = ref<HTMLElement>()

const suggestions = [
  '重疾理赔需要什么材料？',
  '犹豫期内退保能退多少钱？',
  '康宁终身重疾险保哪些病？',
  '理赔进度怎么查？',
]

watch(
  () => [props.messages.length, props.messages[props.messages.length - 1]?.content, chatStore.thinkingSteps.length],
  async () => {
    await nextTick()
    if (scrollContainer.value) {
      scrollContainer.value.scrollTop = scrollContainer.value.scrollHeight
    }
  },
  { deep: true },
)
</script>

<style scoped>
.chat-window {
  flex: 1;
  overflow-y: auto;
  padding: 20px 24px;
}

/* 空状态 */
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  text-align: center;
}

.empty-brand {
  width: 56px;
  height: 56px;
  border-radius: 12px;
  background: linear-gradient(135deg, #2563eb, #1e40af);
  color: white;
  font-size: 22px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 16px;
  letter-spacing: -1px;
}

.empty-state h2 {
  font-size: 20px;
  font-weight: 600;
  color: #1e293b;
  margin-bottom: 6px;
}

.empty-state p {
  color: #94a3b8;
  font-size: 13px;
  margin-bottom: 24px;
}

.suggestions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: center;
  max-width: 520px;
}

.suggestion-chip {
  padding: 7px 14px;
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 18px;
  cursor: pointer;
  font-size: 13px;
  color: #475569;
  transition: all 0.15s;
}

.suggestion-chip:hover {
  border-color: #2563eb;
  color: #2563eb;
  background: #eff6ff;
}

.message-list {
  max-width: 780px;
  margin: 0 auto;
}
</style>