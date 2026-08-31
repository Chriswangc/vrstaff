<template>
  <!--
  ================================================================
  MessageBubble.vue — 消息气泡（企业级，去AI味）
  ================================================================
  设计要点:
    - 用户消息: 右对齐，蓝灰背景，无头像 emoji
    - 客服消息: 左对齐，角色徽章（首字 + 品牌色），角色名标注
    - 角色徽章: 圆角方块 + 角色首字 + 品牌色背景
    - Markdown 渲染: 表格、代码块、列表
    - 流式光标: 仅在流式输出时显示
  ================================================================
  -->
  <div :class="['message-row', message.role]">
    <!-- 用户侧头像 -->
    <div v-if="message.role === 'user'" class="avatar user-avatar">我</div>

    <!-- 消息主体 -->
    <div class="message-body">
      <!-- 角色标签（仅 assistant） -->
      <div v-if="message.role === 'assistant'" class="role-label">
        <span class="role-badge" :style="{ background: role.color }">{{ role.badge }}</span>
        <span class="role-name">{{ role.name }}</span>
        <span class="role-time">{{ formatTime(message.created_at) }}</span>
      </div>

      <!-- 用户时间戳 -->
      <div v-if="message.role === 'user'" class="user-time">{{ formatTime(message.created_at) }}</div>

      <!-- 消息内容 -->
      <div class="message-content markdown-body" v-html="renderedContent" />

      <!-- 流式光标 -->
      <span v-if="isStreaming" class="stream-cursor" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import type { Message } from '../stores/conversation'
import type { AgentRole } from '../stores/chat'

const props = defineProps<{
  message: Message
  role: AgentRole
  isStreaming: boolean
}>()

const md = new MarkdownIt({
  breaks: true,
  linkify: true,
})

const renderedContent = computed(() => {
  if (!props.message.content) return ''
  return md.render(props.message.content)
})

function formatTime(iso: string): string {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}
</script>

<style scoped>
.message-row {
  display: flex;
  gap: 10px;
  padding: 14px 0;
  animation: fadeIn 0.25s ease;
}

.message-row.user {
  flex-direction: row-reverse;
}

/* 头像/徽章 */
.avatar {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 600;
  color: white;
  flex-shrink: 0;
}

.user-avatar {
  background: #475569;
}

.message-body {
  max-width: 72%;
  min-width: 80px;
}

/* 角色标签 */
.role-label {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 5px;
}

.role-badge {
  width: 20px;
  height: 20px;
  border-radius: 5px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 600;
  color: white;
}

.role-name {
  font-size: 12px;
  color: #334155;
  font-weight: 500;
}

.role-time, .user-time {
  font-size: 11px;
  color: #94a3b8;
}

.user-time {
  text-align: right;
  margin-bottom: 5px;
}

/* 消息内容 */
.message-content {
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.65;
  word-break: break-word;
}

.assistant .message-content {
  background: #ffffff;
  border: 1px solid #e2e8f0;
}

.user .message-content {
  background: #2563eb;
  color: white;
}

/* 流式光标 */
.stream-cursor {
  display: inline-block;
  width: 7px;
  height: 16px;
  background: #2563eb;
  border-radius: 1px;
  animation: blink 1s steps(2) infinite;
  vertical-align: text-bottom;
  margin-left: 2px;
}

@keyframes blink {
  0% { opacity: 1; }
  50% { opacity: 0; }
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}
</style>