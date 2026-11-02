/**
 * DocumentPreview.tsx — 知识库文档原文件预览弹窗
 *
 * 按原始文件类型渲染:
 *   pdf        → 浏览器原生查看器 (后端 /file 返回 application/pdf + inline)
 *   docx       → 后端转好的 HTML, iframe sandbox 载入
 *   markdown   → XMarkdown 渲染
 *   text       → <pre> 等宽展示
 *
 * ⚠️ 为什么必须走 blob URL 而不是直接 `<iframe src="/api/documents/x/file">`:
 *   该端点要 `Authorization: Bearer` header, 而 iframe/embed **无法设置自定义
 *   header** —— 直接写 src 会静默 401, 表现为"点了预览, 框里一片空白"。
 *   正确姿势: fetch(带 header) → res.blob() → URL.createObjectURL → 喂给 iframe。
 *
 * ⚠️ 为什么必须 revokeObjectURL:
 *   blob URL 会一直占着底层 Blob 直到显式释放。反复开关预览 (这正是用户
 *   查资料的常态) 会持续堆积几十 MB 内存, 页面越来越卡, 且不会自动回收。
 *   关闭时必须 revoke —— 本组件在 effect 清理函数里做, 组件卸载/换文档/
 *   StrictMode 双调用都能覆盖到。
 */

import { useEffect, useState } from 'react'
import { Modal, Spin, Typography } from 'antd'
import { XMarkdown } from '@ant-design/x-markdown'
import { fetchDocumentFile, fetchDocumentPreview } from '../api/documents'
import type { ImportedDocument } from '../api/documents'

const { Text } = Typography

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; blobUrl?: string; text?: string }

export default function DocumentPreview({
  doc,
  onClose,
  inline,
}: {
  /** null 表示不展示 */
  doc: ImportedDocument | null
  onClose?: () => void
  /**
   * ⭐ 内联模式 (2026-10-29 双模块 IA 重塑): 不套 Modal, 直接把内容铺出来。
   *   文档预览现在住在**右侧抽屉**里 —— 再套一层 Modal 会变成"抽屉里弹窗",
   *   视觉上多一层框, 而且 ESC/遮罩会互相抢。
   */
  inline?: boolean
}) {
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  // ⭐ 每次 doc 变化: 拉内容, 并在清理时释放上一份 blob URL
  useEffect(() => {
    if (!doc) {
      setState({ kind: 'loading' })
      return
    }
    let cancelled = false
    let objectUrl: string | null = null
    setState({ kind: 'loading' })

    const run = async () => {
      try {
        if (doc.type === 'pdf') {
          // 走原文件通道: 浏览器原生 PDF 查看器保留版式
          const blob = await fetchDocumentFile(doc.id)
          if (cancelled) return
          objectUrl = URL.createObjectURL(blob)
          setState({ kind: 'ready', blobUrl: objectUrl })
        } else {
          // docx / markdown / text 都由后端出内容
          const text = await fetchDocumentPreview(doc.id)
          if (cancelled) return
          if (doc.type === 'docx') {
            // HTML 走 blob URL + sandbox iframe, 不直接 dangerouslySetInnerHTML
            objectUrl = URL.createObjectURL(
              new Blob([wrapDocxHtml(text)], { type: 'text/html;charset=utf-8' }),
            )
            setState({ kind: 'ready', blobUrl: objectUrl })
          } else {
            setState({ kind: 'ready', text })
          }
        }
      } catch (e: any) {
        if (cancelled) return
        // ⚠️ 如实展示后端给出的原因 (如"旧版本导入未保留原文件"),
        //   不用笼统的"加载失败" —— 用户需要知道是自己文档的锅、且知道怎么解决
        setState({ kind: 'error', message: e?.message || '预览加载失败' })
      }
    }

    run()

    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [doc?.id, doc?.type])

  if (!doc) return null

  // ⭐ 内联模式与弹窗模式**共用同一份内容体**（2026-10-29 批次 8-E 去重）。
  //   此前两处各写一份 ⇒ 同一份渲染逻辑有**两个真相源**（改一处漏一处），
  //   而且"截断错误消息 / markdown 不再渲染成标题 / text 不再用 <pre>"这类变异
  //   只能命中其中一份 ⇒ **另一半实际上没被守住**（变异清单还因此判"锚点命中
  //   2 次"而整条跳过 ⇒ 那 5 条守卫一度既没生效、也没报警）。
  //   去重后：一条变异命中唯一一份 ⇒ 内联与弹窗**两种模式同时被守**。
  const body = (
    <>
      {state.kind === 'loading' && (
        <div style={styles.center}>
          <Spin />
          <div style={styles.loadingText}>正在加载预览...</div>
        </div>
      )}

      {state.kind === 'error' && (
        <div style={styles.errorBox}>
          <Text type="danger">{state.message}</Text>
        </div>
      )}

      {state.kind === 'ready' && doc.type === 'pdf' && state.blobUrl && (
        <iframe title={doc.name} src={state.blobUrl} style={styles.frame} />
      )}

      {state.kind === 'ready' && doc.type === 'docx' && state.blobUrl && (
        // ⚠️ sandbox 不给 allow-scripts: 转换器已做 HTML 转义,
        //   这层是对"万一转义有漏"的兜底, 不是替代
        <iframe title={doc.name} src={state.blobUrl} sandbox="" style={styles.frame} />
      )}

      {state.kind === 'ready' && doc.type === 'markdown' && state.text && (
        <div style={styles.scrollArea}>
          <XMarkdown>{state.text}</XMarkdown>
        </div>
      )}

      {state.kind === 'ready' && doc.type === 'text' && state.text != null && (
        <pre style={styles.pre}>{state.text}</pre>
      )}

      {state.kind === 'ready' &&
        !['pdf', 'docx', 'markdown', 'text'].includes(doc.type) && (
          <div style={styles.errorBox}>
            <Text type="secondary">该文件类型暂不支持预览，请下载后查看。</Text>
          </div>
        )}
    </>
  )

  // ⭐ 内联模式: 只铺内容, 不套 Modal。
  if (inline) {
    return (
      <div style={styles.body} data-testid="document-preview-inline">
        {body}
      </div>
    )
  }

  return (
    <Modal
      open={!!doc}
      onCancel={onClose}
      footer={null}
      width="70vw"
      destroyOnHidden
      title={
        <span>
          {doc.name}
          <Text type="secondary" style={{ marginLeft: 8, fontWeight: 400 }}>
            {doc.type.toUpperCase()} · {(doc.size / 1024).toFixed(0)} KB
          </Text>
        </span>
      }
      styles={{ body: { paddingTop: 12 } }}
    >
      <div style={styles.body}>{body}</div>
    </Modal>
  )
}

/** 给 docx 转换结果套一层最小页面样式 (只影响观感, 不引入任何脚本) */
function wrapDocxHtml(body: string): string {
  return `<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
  body { font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
         line-height: 1.7; color: #1f2328; padding: 24px; margin: 0; }
  h1,h2,h3,h4,h5,h6 { line-height: 1.35; margin: 1.2em 0 .6em; }
  table { border-collapse: collapse; margin: 1em 0; }
  td { border: 1px solid #d0d7de; padding: 6px 10px; }
</style></head><body>${body}</body></html>`
}

const styles: Record<string, React.CSSProperties> = {
  body: {
    minHeight: 360,
    maxHeight: '70vh',
    display: 'flex',
    flexDirection: 'column',
  },
  center: {
    flex: 1,
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 12,
    padding: 48,
  },
  loadingText: {
    fontSize: 'var(--text-sm)',
    color: 'var(--text-tertiary)',
  },
  errorBox: {
    padding: 24,
    textAlign: 'center',
    // ⭐ 凹陷面用 --bg-hover, **不是** --bg-subtle ——
    //   浅色主题下 --bg-subtle 就是白(#FFFFFF), 而这里浮在白面板上
    //   ⇒ 白卡涂白 = 隐形 (tokens.css 纪律 2)。
    background: 'var(--bg-hover)',
    border: '1px solid var(--border-default)',
    borderRadius: 'var(--radius-lg)',
  },
  frame: {
    width: '100%',
    height: '70vh',
    border: 'none',
    borderRadius: 'var(--radius-lg)',
    background: 'var(--bg-canvas)',
  },
  scrollArea: {
    flex: 1,
    overflowY: 'auto',
    padding: '8px 4px',
  },
  pre: {
    flex: 1,
    overflowY: 'auto',
    margin: 0,
    padding: 16,
    // ⭐ 代码块是**凹陷面** ⇒ 用 --bg-hover(tokens.css 纪律 2 明写"代码块");
    //   此前用 --bg-subtle = 白 ⇒ 落在白面板上等于没画底。
    background: 'var(--bg-hover)',
    border: '1px solid var(--border-default)',
    borderRadius: 'var(--radius-lg)',
    fontFamily: 'var(--font-mono, monospace)',
    fontSize: 'var(--text-sm)',
    lineHeight: 1.6,
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
  },
}
