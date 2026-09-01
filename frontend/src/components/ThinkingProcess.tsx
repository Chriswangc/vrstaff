/**
 * ThinkingProcess.tsx — 思考过程时间线
 *
 * 可折叠，思考中展开，完成后自动折叠
 */

import { useState, useEffect } from 'react'
import type { ThinkingStep } from '../stores/chat'

interface Props {
  steps: ThinkingStep[]
  isThinking: boolean
}

function roleFromIntent(intent: string): string {
  const map: Record<string, string> = {
    knowledge: '知识管家',
    business: '业务专家',
    troubleshoot: 'IT工程师',
    claim: '工单专员',
    transfer: '接线员',
    general: '小助手',
  }
  return map[intent] || intent
}

export default function ThinkingProcess({ steps, isThinking }: Props) {
  const [collapsed, setCollapsed] = useState(false)

  useEffect(() => {
    setCollapsed(!isThinking)
  }, [isThinking])

  return (
    <div style={{
      background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 8,
      marginBottom: 12, overflow: 'hidden', transition: 'all 0.2s',
    }}>
      {/* 折叠/展开头部 */}
      <div
        onClick={() => setCollapsed(!collapsed)}
        style={{
          display: 'flex', alignItems: 'center', gap: 8,
          padding: '8px 12px', cursor: 'pointer', userSelect: 'none',
          transition: 'background 0.15s',
        }}
        onMouseEnter={(e) => { e.currentTarget.style.background = '#f1f5f9' }}
      >
        <span style={{
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          width: 18, height: 18, color: isThinking ? '#2563eb' : '#64748b',
        }}>
          {isThinking ? (
            <svg className="spinner" viewBox="0 0 24 24" width="14" height="14">
              <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" fill="none" strokeDasharray="31 63" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M9 12l2 2 4-4" />
            </svg>
          )}
        </span>
        <span style={{ flex: 1, fontSize: 13, color: '#475569', fontWeight: 500 }}>
          {isThinking ? '正在分析您的问题...' : `分析完成（${steps.length} 步）`}
        </span>
        <span style={{
          fontSize: 10, color: '#94a3b8',
          transform: collapsed ? 'rotate(-90deg)' : 'none',
          transition: 'transform 0.2s',
        }}>▾</span>
      </div>

      {/* 步骤时间线 */}
      {!collapsed && (
        <div style={{ padding: '4px 12px 10px' }}>
          {steps.map((step, i) => {
            const isCurrent = isThinking && i === steps.length - 1
            return (
              <div key={step.step} style={{
                display: 'flex', alignItems: 'flex-start', gap: 8,
                padding: '4px 0', position: 'relative',
              }}>
                {/* 连接线 */}
                {i < steps.length - 1 && (
                  <div style={{
                    position: 'absolute', left: 9, top: 22, bottom: -4,
                    width: 1, background: '#cbd5e1',
                  }} />
                )}
                {/* Marker */}
                <div style={{
                  width: 18, height: 18, borderRadius: '50%',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  fontSize: 10, fontWeight: 600, zIndex: 1, flexShrink: 0,
                  animation: isCurrent ? 'pulse 1.5s ease-in-out infinite' : undefined,
                }}>
                  {step.status === 'done' ? (
                    <span style={{
                      background: '#059669', color: '#fff',
                      width: 18, height: 18, borderRadius: '50%',
                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                      fontSize: 11,
                    }}>✓</span>
                  ) : (
                    <span style={{ background: '#e2e8f0', color: '#64748b' }}>{i + 1}</span>
                  )}
                </div>
                {/* 内容 */}
                <div style={{
                  display: 'flex', flexWrap: 'wrap', alignItems: 'center',
                  gap: 6, fontSize: 12, lineHeight: 1.6, paddingTop: 1,
                }}>
                  <span style={{ color: '#334155', fontWeight: 500 }}>{step.label}</span>
                  <span style={{ color: '#94a3b8' }}>{step.desc}</span>
                  {step.data && (
                    <span style={{ color: '#2563eb', fontSize: 11 }}>
                      {step.data.intent && `→ ${roleFromIntent(step.data.intent)}`}
                      {step.data.entities?.length > 0 && `→ ${step.data.entities.join('、')}`}
                      {step.data.result_count !== undefined && `→ ${step.data.result_count} 条结果`}
                      {step.data.disclaimer && '→ 已添加声明'}
                    </span>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}