/**
 * ============================================================
 * ui/DetailDrawer.tsx — 详情抽屉 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23:
 *   右侧、宽 min(880px, 100vw)、**非模态** (mask={false} —— 开着抽屉左边的列表仍可点)、
 *   不抢焦点 (autoFocus={false}, Esc 由 useDrawerEscape 在 document 上兜底)。
 *   与 URL **双向同步**: 打开写 `?detail=<id>`, 关闭摘掉 ⇒ 可刷新、可分享、
 *   浏览器后退 = 关抽屉。
 *
 * ⭐ 同步的三条规则 (每条都幂等; 「同步过」记在 syncedId 里):
 *   ① 打开且带 id ⇒ URL 上有 detail=<id> (push, 不 replace ⇒ 后退能关抽屉);
 *   ② 同步过之后 URL 上的 id 没了 ⇒ 是浏览器后退 ⇒ 关抽屉;
 *      同步过之后抽屉关了 ⇒ 是用户关的 ⇒ 摘掉 detail。
 *   ③ 关着但 URL 上有 id ⇒ 这是**深链落地**, 不是脏参数: 通知页面 (onDeepLink),
 *      由页面加载记录后打开抽屉; **只有页面明确回 false (记录不存在) 才摘掉它**。
 *      ⚠️ 不许在这里「关着就顺手摘掉」—— 那次导航是异步落地的, 会在页面加载完、
 *      抽屉打开之后才到, 把刚打开的抽屉又关掉 (规则②被误触发)。
 *
 * ⚠️ 必须渲染在路由里 (useSearchParams)。
 */

import { useCallback, useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { Drawer } from 'antd'
import { useSearchParams } from 'react-router-dom'
import { useDrawerEscape } from '../../hooks/useDrawerEscape'

export interface DetailDrawerProps {
  open: boolean
  onClose: () => void
  title?: ReactNode
  /** 标题右侧的额外内容 (状态标签、操作钮)。 */
  extra?: ReactNode
  footer?: ReactNode
  children?: ReactNode
  /** 当前记录 id; 打开时写进 URL。缺省 = 不同步 URL。 */
  detailId?: string | null
  /**
   * 深链落地 (?detail=<id> 直接进页面) 时通知页面加载这条记录并打开抽屉。
   * 每个 id 只通知一次。回 false (或回 false 的 Promise) = 记录不存在 ⇒ 摘掉 URL 上的 id。
   */
  onDeepLink?: (id: string) => boolean | void | Promise<boolean | void>
  loading?: boolean
  testId?: string
}

export default function DetailDrawer({
  open,
  onClose,
  title,
  extra,
  footer,
  children,
  detailId,
  onDeepLink,
  loading,
  testId = 'ui-detail-drawer',
}: DetailDrawerProps) {
  const [params, setParams] = useSearchParams()
  const urlId = params.get('detail')
  const syncedId = useRef<string | null>(null)
  const notifiedId = useRef<string | null>(null)

  const clearDetailParam = useCallback(() => {
    setParams(
      (prev) => {
        prev.delete('detail')
        return prev
      },
      { replace: true },
    )
  }, [setParams])

  // ① / ②
  useEffect(() => {
    if (open && detailId) {
      if (urlId === detailId) {
        syncedId.current = detailId
      } else if (syncedId.current === detailId) {
        // 同步过之后 URL 上的 id 没了 ⇒ 浏览器后退
        syncedId.current = null
        onClose()
      } else {
        // 首次打开 (或换了一条记录): 写入 URL, push ⇒ 后退能关抽屉
        setParams(
          (prev) => {
            prev.set('detail', detailId)
            return prev
          },
          { replace: false },
        )
      }
      return
    }
    if (!open) {
      // 同步过之后抽屉关了 ⇒ 用户关的 ⇒ 摘掉; 深链刚进来的 (没同步过) 不动
      if (urlId && syncedId.current === urlId) clearDetailParam()
      syncedId.current = null
    }
  }, [open, detailId, urlId, setParams, onClose, clearDetailParam])

  // ③ 深链落地
  useEffect(() => {
    if (open || !urlId || !onDeepLink || notifiedId.current === urlId) return
    notifiedId.current = urlId
    const verdict = onDeepLink(urlId)
    if (verdict === false) {
      clearDetailParam()
      return
    }
    if (verdict && typeof (verdict as Promise<boolean | void>).then === 'function') {
      void (verdict as Promise<boolean | void>).then((found) => {
        if (found === false) clearDetailParam()
      })
    }
  }, [open, urlId, onDeepLink, clearDetailParam])

  useDrawerEscape(open, onClose)

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width="min(880px, 100vw)"
      mask={false}
      autoFocus={false}
      className="ui-drawer"
      title={title}
      extra={extra}
      footer={footer}
      loading={loading}
      destroyOnHidden
      data-testid={testId}
    >
      {children}
    </Drawer>
  )
}
