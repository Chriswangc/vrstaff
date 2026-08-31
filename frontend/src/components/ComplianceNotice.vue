<template>
  <!--
  ================================================================
  ComplianceNotice.vue — 合规提示条（企业风格）
  ================================================================
  -->
  <div v-if="visible" class="compliance-notice">
    <div class="notice-content">
      <svg class="notice-icon" viewBox="0 0 24 24" width="14" height="14" fill="none"
        stroke="currentColor" stroke-width="2">
        <circle cx="12" cy="12" r="10" />
        <path d="M12 8v4M12 16h.01" />
      </svg>
      <span class="notice-text">以上信息仅供参考，具体以官方最新说明为准</span>
      <button class="transfer-btn" @click="$emit('transfer')">转人工客服</button>
    </div>
  </div>
</template>

<script setup lang="ts">
defineProps<{
  visible: boolean
}>()

defineEmits<{
  transfer: []
}>()
</script>

<style scoped>
.compliance-notice {
  padding: 6px 24px;
  background: #fffbeb;
  border-top: 1px solid #fef3c7;
  flex-shrink: 0;
}

.notice-content {
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: 780px;
  margin: 0 auto;
  font-size: 12px;
  color: #92400e;
}

.notice-icon {
  flex-shrink: 0;
  color: #d97706;
}

.notice-text {
  flex: 1;
}

.transfer-btn {
  padding: 3px 12px;
  background: white;
  border: 1px solid #d97706;
  color: #b45309;
  border-radius: 4px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s;
  flex-shrink: 0;
}

.transfer-btn:hover {
  background: #d97706;
  color: white;
}
</style>