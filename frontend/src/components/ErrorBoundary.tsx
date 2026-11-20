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
        <div className="admin-error-panel">
          <div className="err-box-fs err-box-fs--fs-text-md-fw-600-c-danger-mb-space-2">页面渲染出错</div>
          <div className="err-box-fs-2 err-box-fs-2--fs-sm-c-secondary-mb-space-3">
            {this.state.error?.message || '未知错误'}
          </div>
          <button
            onClick={() => window.location.reload()}
            className="admin-error-notice"
          >重新加载</button>
        </div>
      )
    }
    return this.props.children
  }
}
