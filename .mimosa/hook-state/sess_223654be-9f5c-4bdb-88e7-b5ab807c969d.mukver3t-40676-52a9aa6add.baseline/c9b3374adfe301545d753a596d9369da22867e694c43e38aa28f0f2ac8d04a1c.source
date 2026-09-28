/**
 * ErrorBoundary.tsx — 全局错误边界（防止单个组件崩了导致白屏）
 */

import { Component, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  error?: Error
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, info: { componentStack?: string }) {
    // 控制台打印（前端无后端日志时是唯一排查路径）
    // eslint-disable-next-line no-console
    console.error('[ErrorBoundary] caught:', error, info.componentStack)
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          margin: 'var(--space-6)',
          padding: 'var(--space-6)',
          background: 'var(--bg-canvas)',
          border: '1px solid var(--danger)',
          borderRadius: 'var(--radius-md)',
          fontFamily: 'var(--font-body)',
        }}>
          <div style={{
            fontSize: 'var(--text-md)',
            fontWeight: 600,
            color: 'var(--danger)',
            marginBottom: 'var(--space-2)',
          }}>页面渲染出错</div>
          <div style={{
            fontSize: 'var(--text-sm)',
            color: 'var(--text-secondary)',
            marginBottom: 'var(--space-3)',
          }}>
            {this.state.error?.message || '未知错误'}
          </div>
          <button
            onClick={() => window.location.reload()}
            style={{
              padding: '6px 12px',
              border: '1px solid var(--border-default)',
              background: 'var(--bg-canvas)',
              color: 'var(--text-primary)',
              borderRadius: 'var(--radius-md)',
              cursor: 'pointer',
              fontSize: 'var(--text-sm)',
            }}
          >重新加载</button>
        </div>
      )
    }
    return this.props.children
  }
}
