/**
 * ThinkingProcess.tsx — 检索依据面板
 *
 * 旧版: 默认展开的时间线，旋转/spinner/脉冲/绿色勾号
 * 新版: 回答卡片底部"查看检索依据"链接点击后展开，极简来源列表
 */

import { useState } from 'react'
import type { ThinkingStep } from '../stores/chat'

interface Props {
  steps: ThinkingStep[]
  isThinking: boolean
}

/** 意图 → 服务类型标签 */
function roleFromIntent(intent: string): string {
  const map: Record<string, string> = {
    knowledge: '知识查询',
    business: '业务流程',
    troubleshoot: '故障排查',
    claim: '工单服务',
    transfer: '转人工',
    general: '',
  }
  return map[intent] || ''
}

export default function ThinkingProcess({ steps, isThinking }: Props) {
  const [expanded, setExpanded] = useState(false)

  if (!steps.length && !isThinking) return null

  return (
    <div style={{ marginBottom: 12 }}>
      {/* 折叠/展开链接 */}
      <div
        onClick={() => setExpanded(!expanded)}
        style={{
          fontSize: 'var(--font-size-caption)',
          color: 'var(--color-primary)',
          cursor: 'pointer',
          userSelect: 'none',
          transition: 'color 0.2s ease',
        }}
      >
        {expanded ? '收起检索依据 ▾' : `查看检索依据 ▸`}
      </div>

      {/* 展开后的极简来源列表 */}
      {expanded && (
        <div style={{
          marginTop: 8,
          padding: 'var(--space-md)',
          background: 'var(--color-bg-section)',
          borderRadius: 'var(--radius-md)',
          border: '1px solid var(--color-border-light)',
        }}>
          {steps.map((step, i) => (
            <div key={step.step} style={{
              display: 'flex', alignItems: 'flex-start', gap: 8,
              padding: '4px 0', fontSize: 'var(--font-size-caption)',
              color: 'var(--color-text-secondary)', lineHeight: 1.5,
            }}>
              <span style={{ color: 'var(--color-text-tertiary)', flexShrink: 0 }}>{i + 1}.</span>
              <span>
                <span style={{ fontWeight: 500, color: 'var(--color-text)' }}>{step.label}</span>
                <span style={{ color: 'var(--color-text-tertiary)', marginLeft: 6 }}>{step.desc}</span>
                {step.data?.intent && (
                  <span style={{ color: 'var(--color-primary)', marginLeft: 6 }}>
                    → {roleFromIntent(step.data.intent)}
                  </span>
                )}
                {step.data?.entities?.length > 0 && (
                  <span style={{ color: 'var(--color-text-secondary)', marginLeft: 6 }}>
                    → {step.data.entities.join('、')}
                  </span>
                )}
                {step.data?.result_count !== undefined && (
                  <span style={{ color: 'var(--color-text-secondary)', marginLeft: 6 }}>
                    → {step.data.result_count} 条结果
                  </span>
                )}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}