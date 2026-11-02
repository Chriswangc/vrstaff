/**
 * ============================================================
 * useDrawerEscape.ts — 抽屉开着时, ESC 在**焦点不在抽屉里**时也能关掉它
 * ============================================================
 *
 * ⭐⭐⭐ 为什么要自己兜 (2026-10-31 批次 8-W 实测踩到):
 *   rc-drawer 的 ESC 处理挂在**面板**的 `onKeyDown` 上
 *   (node_modules/rc-drawer/es/DrawerPopup.js 的 `onPanelKeyDown`),
 *   而**只有** `autoFocus` 才会把焦点移进面板
 *   (同文件的 `if (open && autoFocus) panelRef.current.focus(...)`)。
 *   ⇒ 8-W 给所有抽屉外壳加了 `autoFocus={false}`（非模态面板不该抢用户的位置）
 *   ⇒ 焦点留在抽屉**外** ⇒ ESC 的按键**到不了面板** ⇒ **ESC 关不掉抽屉**。
 *   ⇒ 这是 8-W 的 `autoFocus={false}` 直接引入的回归,
 *     由本批浏览器级回归在 `extensions.spec.ts` 上**当场抓到**
 *     （「点检测 → 抽屉列出工具 → 按 ESC → 抽屉还在」）。
 *
 * ⭐ 修法: 焦点在抽屉**外**时, 由本 hook 在 document 上兜住 ESC;
 *   焦点在抽屉**内**时**不插手** —— 交给 rc-drawer 自己处理
 *   (它的处理会 `event.stopPropagation()`), 免得关两次。
 *
 * ⭐ 纪律: 这是「**规则只写一处**」的又一处 ——
 *   4 个抽屉外壳都用它, 新增外壳照抄即可;
 *   `frontend/tests/drawerFamily.test.tsx` 会扫**每个**外壳都接了这个兜底,
 *   且有一条**行为级**用例（焦点在抽屉外按 ESC ⇒ 真的关掉了）。
 *
 * ⚠️ 为什么连 Modal / 下拉也一起躲开:
 *   权限弹窗（`DocumentPermissionModal`）是**模态**的, 用户正在里面做决定。
 *   若此时按 ESC 把抽屉也关掉, 等于"决定还没做完, 底下的抽屉先没了"。
 *   ⇒ 焦点在 Modal / 下拉里时**不碰**抽屉。
 */

import { useEffect } from 'react'

/**
 * 焦点在这些容器里时**不**由本 hook 处理。
 * - `.ant-drawer-content`: rc-drawer 自己的面板处理器管（它会 stopPropagation）
 * - `.ant-modal-wrap` / `.ant-modal-root`: 模态对话框正在让用户做决定
 * - `.ant-select-dropdown` / `.ant-dropdown`: 下拉正在展开
 */
const HANDLED_ELSEWHERE = '.ant-drawer-content, .ant-modal-wrap, .ant-modal-root, .ant-select-dropdown, .ant-dropdown'

/**
 * 抽屉开着时, 让 ESC 在**焦点不在抽屉里**时也能关掉它。
 *
 * @param open  抽屉是否开着
 * @param onClose 关闭回调（一般是抽屉 store 的 close / 组件自己的 onClose）
 */
export function useDrawerEscape(open: boolean, onClose: () => void): void {
  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' && e.key !== 'Esc') return
      const target = e.target as HTMLElement | null
      // 焦点已经在抽屉 / 模态框 / 下拉里 ⇒ 交给那一层自己处理
      if (target && typeof target.closest === 'function' && target.closest(HANDLED_ELSEWHERE)) {
        return
      }
      onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])
}
