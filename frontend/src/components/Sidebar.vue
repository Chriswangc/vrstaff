<template>
  <!--
  ================================================================
  Sidebar.vue — 对话历史侧边栏（企业风格）
  ================================================================
  -->
  <aside class="sidebar">
    <div class="sidebar-header">
      <button class="new-chat-btn" @click="$emit('create')">
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M12 5v14M5 12h14" />
        </svg>
        新建会话
      </button>
    </div>

    <div class="section-label">历史会话</div>

    <!-- 对话列表 -->
    <div class="conversation-list">
      <div
        v-for="conv in conversations"
        :key="conv.id"
        :class="['conversation-item', { active: conv.id === activeId }]"
        @click="$emit('select', conv.id)"
      >
        <div class="conv-indicator" />
        <div class="conv-main">
          <div class="conv-title">{{ conv.title }}</div>
          <div class="conv-meta">
            <span>{{ formatTime(conv.updated_at) }}</span>
            <span v-if="conv.message_count">{{ conv.message_count }} 条</span>
          </div>
        </div>
        <button
          class="conv-delete"
          title="删除会话"
          @click.stop="$emit('delete', conv.id)"
        >
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6" />
          </svg>
        </button>
      </div>

      <!-- 空状态 -->
      <div v-if="conversations.length === 0" class="empty-state">
        <p>暂无历史会话</p>
        <p class="sub">点击上方按钮开始</p>
      </div>
    </div>

    <!-- 底部版本信息 -->
    <div class="sidebar-footer">VRstaff v1.0</div>
  </aside>
</template>

<script setup lang="ts">
import type { Conversation } from '../stores/conversation'

defineProps<{
  conversations: Conversation[]
  activeId: string | null
}>()

defineEmits<{
  select: [id: string]
  create: []
  delete: [id: string]
}>()

function formatTime(iso: string): string {
  if (!iso) return ''
  const date = new Date(iso)
  const now = new Date()
  const diff = now.getTime() - date.getTime()
  const minutes = Math.floor(diff / 60000)
  const hours = Math.floor(diff / 3600000)
  const days = Math.floor(diff / 86400000)

  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  if (hours < 24) return `${hours} 小时前`
  if (days < 7) return `${days} 天前`
  return date.toLocaleDateString('zh-CN')
}
</script>

<style scoped>
.sidebar {
  width: 260px;
  min-width: 260px;
  height: 100vh;
  background: #ffffff;
  border-right: 1px solid #e2e8f0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.sidebar-header {
  padding: 14px 14px 10px;
}

.new-chat-btn {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px;
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s;
}

.new-chat-btn:hover {
  background: #1d4ed8;
}

.section-label {
  padding: 4px 18px 8px;
  font-size: 11px;
  color: #94a3b8;
  font-weight: 500;
  letter-spacing: 0.5px;
}

.conversation-list {
  flex: 1;
  overflow-y: auto;
  padding: 0 10px;
}

.conversation-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 8px;
  margin-bottom: 2px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.12s;
  border: 1px solid transparent;
}

.conversation-item:hover {
  background: #f8fafc;
}

.conversation-item.active {
  background: #eff6ff;
  border-color: #bfdbfe;
}

.conv-indicator {
  width: 3px;
  height: 28px;
  border-radius: 2px;
  background: transparent;
  flex-shrink: 0;
}

.conversation-item.active .conv-indicator {
  background: #2563eb;
}

.conv-main {
  flex: 1;
  min-width: 0;
}

.conv-title {
  font-size: 13px;
  color: #1e293b;
  margin-bottom: 3px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.conv-meta {
  display: flex;
  gap: 8px;
  font-size: 11px;
  color: #94a3b8;
}

.conv-delete {
  border: none;
  background: none;
  color: #cbd5e1;
  cursor: pointer;
  padding: 4px;
  border-radius: 4px;
  opacity: 0;
  transition: all 0.12s;
  flex-shrink: 0;
}

.conversation-item:hover .conv-delete {
  opacity: 1;
}

.conv-delete:hover {
  color: #dc2626;
  background: #fef2f2;
}

.empty-state {
  text-align: center;
  padding: 36px 16px;
  color: #94a3b8;
  font-size: 13px;
}

.empty-state .sub {
  font-size: 11px;
  margin-top: 4px;
}

.sidebar-footer {
  padding: 10px 18px;
  font-size: 11px;
  color: #cbd5e1;
  border-top: 1px solid #f1f5f9;
}
</style>