<template>
  <!--
  ================================================================
  ThinkingProcess.vue — 思考过程时间线
  ================================================================
  在 AI 回答前展示 Agent 管线各步骤的执行进度
  每个步骤显示: 序号 + 标签 + 描述 + 完成标记
  当前正在执行的步骤（最后一个）显示旋转加载图标
  ================================================================
  -->
  <div class="thinking-process" :class="{ collapsed: isCollapsed }">
    <!-- 折叠/展开 头部 -->
    <div class="thinking-header" @click="toggle">
      <span class="thinking-icon" :class="{ spinning: isThinking }">
        <svg v-if="isThinking" class="spinner" viewBox="0 0 24 24" width="14" height="14">
          <circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3" fill="none"
            stroke-dasharray="31 63" />
        </svg>
        <svg v-else viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M9 12l2 2 4-4" />
        </svg>
      </span>
      <span class="thinking-title">
        {{ isThinking ? '正在分析您的问题...' : `分析完成（${steps.length} 步）` }}
      </span>
      <span class="toggle-arrow" :class="{ rotated: isCollapsed }">▾</span>
    </div>

    <!-- 步骤时间线 -->
    <transition name="expand">
      <div v-show="!isCollapsed" class="thinking-steps">
        <div
          v-for="(step, i) in steps"
          :key="step.step"
          class="step-item"
          :class="{ current: isThinking && i === steps.length - 1 }"
        >
          <div class="step-marker">
            <span v-if="step.status === 'done'" class="step-check">✓</span>
            <span v-else class="step-pending">{{ i + 1 }}</span>
          </div>
          <div class="step-content">
            <span class="step-label">{{ step.label }}</span>
            <span class="step-desc">{{ step.desc }}</span>
            <!-- 步骤附加数据（如实体、检索结果数） -->
            <span v-if="step.data" class="step-data">
              <template v-if="step.data.intent">→ {{ roleFromIntent(step.data.intent) }}</template>
              <template v-else-if="step.data.entities?.length">
                → {{ step.data.entities.join('、') }}
              </template>
              <template v-else-if="step.data.result_count !== undefined">
                → {{ step.data.result_count }} 条结果
              </template>
              <template v-else-if="step.data.disclaimer">→ 已添加合规声明</template>
            </span>
          </div>
        </div>
      </div>
    </transition>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import type { ThinkingStep } from '../stores/chat'

const props = defineProps<{
  steps: ThinkingStep[]
  isThinking: boolean
}>()

// 思考中默认展开，思考完自动折叠
const isCollapsed = ref(false)

watch(
  () => props.isThinking,
  (thinking) => {
    isCollapsed.value = !thinking
  },
)

function toggle() {
  isCollapsed.value = !isCollapsed.value
}

/** 意图 → 角色名（展示用，与后端 ROLE_MAP 同步） */
function roleFromIntent(intent: string): string {
  const map: Record<string, string> = {
    product: '保险销售',
    troubleshoot: 'IT支持',
    order: '保单员',
    policy: '法务',
    claim: '理赔员',
    transfer: '接线员',
    general: '机器人',
  }
  return map[intent] || intent
}
</script>

<style scoped>
.thinking-process {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  margin-bottom: 12px;
  overflow: hidden;
  transition: all 0.2s;
}

.thinking-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  cursor: pointer;
  user-select: none;
  transition: background 0.15s;
}

.thinking-header:hover {
  background: #f1f5f9;
}

.thinking-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  color: #64748b;
}

.thinking-icon.spinning {
  color: #2563eb;
}

.spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.thinking-title {
  font-size: 13px;
  color: #475569;
  font-weight: 500;
  flex: 1;
}

.toggle-arrow {
  font-size: 10px;
  color: #94a3b8;
  transition: transform 0.2s;
}

.toggle-arrow.rotated {
  transform: rotate(-90deg);
}

.thinking-steps {
  padding: 4px 12px 10px;
}

.step-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 4px 0;
  position: relative;
}

.step-item:not(:last-child)::before {
  content: '';
  position: absolute;
  left: 9px;
  top: 22px;
  bottom: -4px;
  width: 1px;
  background: #cbd5e1;
}

.step-marker {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  font-weight: 600;
  flex-shrink: 0;
  z-index: 1;
}

.step-check {
  background: #059669;
  color: white;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
}

.step-pending {
  background: #e2e8f0;
  color: #64748b;
}

.step-content {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  line-height: 1.6;
  padding-top: 1px;
}

.step-label {
  color: #334155;
  font-weight: 500;
}

.step-desc {
  color: #94a3b8;
}

.step-data {
  color: #2563eb;
  font-size: 11px;
}

.step-item.current .step-marker {
  animation: pulse 1.5s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

/* 折叠动画 */
.expand-enter-active, .expand-leave-active {
  transition: all 0.2s ease;
  overflow: hidden;
}
.expand-enter-from, .expand-leave-to {
  max-height: 0;
  opacity: 0;
}
.expand-enter-to, .expand-leave-from {
  max-height: 400px;
  opacity: 1;
}
</style>