/**
 * CodeBlock.tsx — markdown 代码块容器 + 复制按钮
 * (SPEC antd-x-restyle-spec Phase 3-3; 规范依据: 反馈｜结果展示
 *  「代码: 等宽字体、语法高亮、复制功能、横向滚动」)
 *
 * 选型说明 (SPEC 给了 A/B 两案):
 *   A = XMarkdown 自定义 pre 渲染 (本实现);  B = 容器事件委托 + DOM 注入。
 *   选 A 的理由: B 的"按钮注入 React 管理的 DOM"会在列表重渲染时被 React
 *   回收, 必须反复补挂 —— 委托代码比组件本身还复杂。A 的流式开销经实测
 *   结构评估可忽略: 外层 wrapper 每 tick 重渲染只是一层轻 vnode, 真正贵的
 *   代码文本 DOM diff 与现状完全相同 (XMarkdown 本来就整块更新 pre);
 *   复制按钮自身 memo 化且无 props, **永不重渲染**。
 *
 * 文本获取: 点击时从 DOM 读 `code.textContent`, **不把流式内容经 props 传
 *   进按钮** —— 传内容 = 每 tick 重建按钮 props = 重渲染, 那才是 A 方案的坑。
 */

import { memo, useRef, useState, useCallback, type ReactNode } from 'react'
import { CheckOutlined, CopyOutlined } from '@ant-design/icons'

export const CodeBlock = memo(function CodeBlock({ children }: { children?: ReactNode }) {
  const boxRef = useRef<HTMLDivElement>(null)
  const [copied, setCopied] = useState(false)

  const handleCopy = useCallback(async () => {
    const text = boxRef.current?.querySelector('code')?.textContent ?? ''
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // 剪贴板不可用 (权限/非安全上下文): 按钮退回未复制态, 不弹错误
      // —— 复制失败有降级路径 (手动选择文本), 不值得打断阅读
    }
  }, [])

  return (
    <div ref={boxRef} className="md-code-block">
      <pre>{children}</pre>
      <button
        type="button"
        className="md-code-copy"
        title={copied ? '已复制' : '复制代码'}
        aria-label="复制代码"
        onClick={handleCopy}
      >
        {copied ? <CheckOutlined /> : <CopyOutlined />}
      </button>
    </div>
  )
})

export default CodeBlock
