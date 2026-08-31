<template>
  <!--
  ================================================================
  ChatInput.vue — 消息输入区（企业风格）
  ================================================================
  -->
  <div class="chat-input">
    <div class="input-wrapper">
      <textarea
        ref="inputRef"
        v-model="inputText"
        class="input-textarea"
        :rows="1"
        placeholder="请描述您的问题..."
        :disabled="disabled"
        @keydown="handleKeydown"
      />
      <div class="input-actions">
        <span class="char-count" :class="{ warn: inputText.length > 500 }">
          {{ inputText.length }}/500
        </span>
        <button
          class="send-btn"
          :disabled="!inputText.trim() || disabled"
          @click="handleSend"
        >
          {{ disabled ? '处理中' : '发送' }}
        </button>
      </div>
    </div>
    <div class="input-hint">
      Enter 发送 · Shift + Enter 换行
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, nextTick, watch } from 'vue'

defineProps<{
  disabled: boolean
}>()

const emit = defineEmits<{
  send: [message: string]
}>()

const inputText = ref('')
const inputRef = ref<HTMLTextAreaElement>()

// 自动增高（最多 4 行）
watch(inputText, async () => {
  await nextTick()
  const el = inputRef.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 96) + 'px'
})

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    handleSend()
  }
}

function handleSend() {
  const text = inputText.value.trim()
  if (!text || text.length > 500) return
  emit('send', text)
  inputText.value = ''
}
</script>

<style scoped>
.chat-input {
  padding: 12px 24px 14px;
  background: white;
  border-top: 1px solid #e2e8f0;
  flex-shrink: 0;
}

.input-wrapper {
  max-width: 780px;
  margin: 0 auto;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  transition: border-color 0.15s;
}

.input-wrapper:focus-within {
  border-color: #2563eb;
  background: white;
}

.input-textarea {
  display: block;
  width: 100%;
  padding: 10px 14px 4px;
  border: none;
  outline: none;
  background: transparent;
  font-size: 14px;
  font-family: inherit;
  line-height: 1.5;
  resize: none;
  color: #1e293b;
  max-height: 96px;
}

.input-textarea::placeholder {
  color: #94a3b8;
}

.input-textarea:disabled {
  opacity: 0.6;
}

.input-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 4px 10px 8px;
}

.char-count {
  font-size: 11px;
  color: #cbd5e1;
}

.char-count.warn {
  color: #dc2626;
}

.send-btn {
  padding: 6px 18px;
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s;
}

.send-btn:hover:not(:disabled) {
  background: #1d4ed8;
}

.send-btn:disabled {
  background: #94a3b8;
  cursor: not-allowed;
}

.input-hint {
  text-align: center;
  font-size: 11px;
  color: #cbd5e1;
  margin-top: 8px;
}
</style>