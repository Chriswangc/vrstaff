/**
 * ============================================================
 * hooks/useOfficeFullscreen.ts — 虚拟办公室的「两层全屏」
 * ============================================================
 *
 * ⭐ 为什么是**两层**而不是一层:
 *   这两种"全屏"解决的是**不同**的问题, 互替不了:
 *
 *   ① **沉浸层**(应用内): 藏起左侧导航与顶栏, 让场景吃掉整屏。
 *      —— 解决"办公室在应用里被外壳挤成一条窄缝"。
 *      浏览器地址栏还在 ⇒ 截屏/演示/多任务都正常。
 *
 *   ② **系统全屏层**(Fullscreen API): 连浏览器边框(地址栏/工具栏)一起铺满。
 *      —— 解决"盯盘时还想再省下 80 像素竖向空间"。
 *      ⚠️ 在 iframe / 受限环境里**可能被拒绝** ⇒ 必须有失败兜底, 不能静默。
 *
 * ⭐ 两层是**逐层**关系, 不是二选一:
 *   普通 → 沉浸 → 系统全屏。
 *   ESC 的语义因此是"退一层":
 *     · 系统全屏里按 ESC ⇒ 浏览器先吃(退出系统全屏) ⇒ 我们回到**沉浸**层;
 *     · 沉浸层里按 ESC ⇒ 我们退出沉浸 ⇒ 回到普通层。
 *   ⇒ 从系统全屏退出来**不**直接掉回普通层: 那会让人以为"系统全屏把界面弄乱了"。
 *
 * ⚠️⚠️ 为什么**不用** `position: fixed` 浮层做沉浸:
 *   App.tsx 的 Content 带 `.view-enter`, 它的入场动画写的是
 *   `animation: view-enter ... both` —— **`both` 意味着动画结束后仍保留**
 *   `transform: translateY(0)`。非 none 的 transform 会给 `position: fixed`
 *   的后代**造出包含块** ⇒ 浮层只会相对内容区铺, 铺不满视口(2026-10-23 实测)。
 *   ⇒ 改走"**把外壳藏起来**"的路子: 让内容区自己变大, 不跟那个 transform 较劲。
 *
 * ⭐ ESC 的归属: 抽屉开着的时候**让给抽屉**。
 *   antd 的 Drawer 默认 `keyboard: true` ⇒ ESC 会被它吃掉。
 *   两边都响应 ⇒ 按一次 ESC 既关抽屉又退出沉浸, 而用户只想关抽屉。
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'

/**
 * body 上的类名。藏外壳的规则住在 styles/office.css 里,
 * 这里只负责**加/摘**这个类 —— 样式与状态分开, 各自可测。
 */
export const OFFICE_IMMERSIVE_BODY_CLASS = 'office-immersive'

export interface UseOfficeFullscreenOptions {
  /**
   * ⭐ 别的浮层(如员工抽屉)开着时, **别抢 ESC**。
   *   见文件头「ESC 的归属」。
   */
  escapeBlocked?: boolean
}

export interface OfficeFullscreenApi {
  /** 沉浸层: 藏起应用外壳, 场景铺满内容区 */
  immersive: boolean
  /** 系统全屏层: 浏览器原生全屏 */
  nativeFullscreen: boolean
  /** 浏览器/环境是否支持原生全屏(不支持就**不显示**那个按钮) */
  nativeSupported: boolean
  /** 原生全屏失败的原因(给用户看的一句话) */
  nativeError: string | null
  /** 挂到页面根元素上 —— 全屏的目标就是它 */
  containerRef: RefObject<HTMLDivElement>
  toggleImmersive: () => void
  exitImmersive: () => void
  toggleNativeFullscreen: () => void
}

/** 目标是不是正在输入的地方(输入框/文本域/可编辑区) */
function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  if (el.isContentEditable) return true
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'
}

/** 环境是否支持原生全屏。**每次渲染现算** ⇒ 守卫可以在渲染前改这个属性。 */
export function isNativeFullscreenSupported(): boolean {
  if (typeof document === 'undefined') return false
  return 'fullscreenEnabled' in document && document.fullscreenEnabled === true
}

export function useOfficeFullscreen(
  options: UseOfficeFullscreenOptions = {},
): OfficeFullscreenApi {
  const [immersive, setImmersive] = useState(false)
  const [nativeFullscreen, setNativeFullscreen] = useState(false)
  const [nativeError, setNativeError] = useState<string | null>(null)
  const containerRef = useRef<HTMLDivElement>(null)

  // ⭐ 用 ref 存"当前值" ⇒ 键盘监听器**只注册一次**, 不会每次状态变都重绑。
  const escapeBlockedRef = useRef(options.escapeBlocked ?? false)
  escapeBlockedRef.current = options.escapeBlocked ?? false
  const immersiveRef = useRef(immersive)
  immersiveRef.current = immersive

  // ── 沉浸层: body 加类(藏外壳) ─────────────────────────────────
  // ⚠️ 清理函数必须**无条件**摘类: 否则用户从沉浸态直接切到别的视图,
  //   侧栏与顶栏会**永久消失**, 而且没有任何报错(与 7-Q 那次"配置写错不报错"同族)。
  useEffect(() => {
    if (!immersive) return
    document.body.classList.add(OFFICE_IMMERSIVE_BODY_CLASS)
    return () => {
      document.body.classList.remove(OFFICE_IMMERSIVE_BODY_CLASS)
    }
  }, [immersive])

  // ── 系统全屏层: 唯一真相源是 document.fullscreenElement ────────
  // ⚠️ 状态**只**从这里同步, 不自己维护 —— 否则"浏览器自己退出了全屏"
  //   (ESC/切标签页)时, 界面会以为还在全屏, 按钮状态与实际不符。
  useEffect(() => {
    const onChange = () => setNativeFullscreen(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', onChange)
    // 挂载时也读一次: 有可能上一次的退出事件发生在本组件挂载之前。
    onChange()
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  // ── 键盘: Esc 退一层, F 切沉浸 ────────────────────────────────
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return
      if (e.key === 'Escape') {
        // 让给抽屉(它自己会关)
        if (escapeBlockedRef.current) return
        // 让给浏览器: 它退出的是**系统全屏层**, 我们随后退到沉浸层
        if (document.fullscreenElement) return
        if (!immersiveRef.current) return
        setImmersive(false)
        return
      }
      if (e.key === 'f' || e.key === 'F') {
        // ⭐ 在输入框里打字不许触发全屏 —— 否则员工名里打个 f 就把界面切了。
        if (isTypingTarget(e.target)) return
        if (document.fullscreenElement) return
        setImmersive((v) => !v)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  const toggleImmersive = useCallback(() => setImmersive((v) => !v), [])
  const exitImmersive = useCallback(() => setImmersive(false), [])

  const toggleNativeFullscreen = useCallback(async () => {
    const el = containerRef.current
    if (!el) return
    setNativeError(null)
    try {
      if (document.fullscreenElement) {
        if (typeof document.exitFullscreen === 'function') {
          await document.exitFullscreen()
        }
        return
      }
      if (typeof el.requestFullscreen !== 'function') {
        setNativeError('当前环境不支持系统全屏')
        return
      }
      await el.requestFullscreen()
      // ⭐ 进系统全屏 ⇒ **同时**进沉浸层。
      //   系统全屏只把这一个元素铺满屏幕, 而"铺满后的布局"(去标题/吃满宽度)
      //   是沉浸层的职责 ⇒ 不切的话会得到"全屏了但仍按窄版式排"的怪样子。
      setImmersive(true)
    } catch (e: any) {
      // ⚠️ 被拒(常见于 iframe 未给 allow="fullscreen")⇒ **说清楚**,
      //   绝不静默失败 —— 静默失败会让人以为"按钮坏了"。
      setNativeError(e?.message ? `系统全屏被拒绝：${e.message}` : '系统全屏被拒绝')
    }
  }, [])

  return {
    immersive,
    nativeFullscreen,
    nativeSupported: isNativeFullscreenSupported(),
    nativeError,
    containerRef,
    toggleImmersive,
    exitImmersive,
    toggleNativeFullscreen,
  }
}
