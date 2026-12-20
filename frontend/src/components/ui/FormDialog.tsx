/**
 * ============================================================
 * ui/FormDialog.tsx — 表单弹窗 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23:
 *   居中、宽 720 (上限 calc(100vw - 24px)); 页脚「取消」在左、「保存」在右;
 *   **提交中禁止关闭** —— 点遮罩永远不关, 提交中关闭钮隐藏、Esc 无效、取消禁用。
 *
 * ⭐ onOk 返回的 Promise 结束前, 确认按钮转圈; **关不关由调用方决定**
 *   (保存成功后把 open 置回 false), 本组件不替调用方关。
 *   onOk 抛错时这里只把转圈收回去, 失败提示由调用方在表单里给。
 *
 * ⚠️ 高度受限时只有正文滚动 (styles/ui.css): 页头与页脚始终可见。
 */

import { useState } from 'react'
import type { ReactNode } from 'react'
import { Button, Modal } from 'antd'

export interface FormDialogProps {
  open: boolean
  title: ReactNode
  children?: ReactNode
  /** 取消 / 关闭 / Esc。提交中不会被触发。 */
  onCancel: () => void
  /** 点确认。返回 Promise ⇒ 结束前按钮转圈。 */
  onOk: () => void | Promise<void>
  confirmText?: ReactNode
  cancelText?: ReactNode
  /** 外部指定的提交中 (比如等别的接口); 与内部转圈取或。 */
  busy?: boolean
  okDisabled?: boolean
  okDanger?: boolean
  /** 宽度 (px), 默认 720。 */
  width?: number
  testId?: string
}

export default function FormDialog({
  open,
  title,
  children,
  onCancel,
  onOk,
  confirmText,
  cancelText,
  busy = false,
  okDisabled = false,
  okDanger = false,
  width = 720,
  testId = 'ui-form-dialog',
}: FormDialogProps) {
  const [pending, setPending] = useState(false)
  const isBusy = busy || pending

  const handleOk = () => {
    setPending(true)
    Promise.resolve()
      .then(onOk)
      .catch(() => {
        // 失败由调用方在表单里提示; 这里只负责把转圈收回去。
      })
      .finally(() => setPending(false))
  }

  return (
    <Modal
      open={open}
      centered
      title={title}
      width={`min(${width}px, calc(100vw - 24px))`}
      className="ui-dialog"
      onCancel={onCancel}
      closable={!isBusy}
      maskClosable={false}
      keyboard={!isBusy}
      destroyOnHidden
      footer={
        <div className="ui-dialog__footer" data-testid="ui-form-dialog-footer">
          <Button onClick={onCancel} disabled={isBusy}>
            {cancelText ?? '取消'}
          </Button>
          <Button
            type="primary"
            danger={okDanger}
            loading={isBusy}
            disabled={!isBusy && okDisabled}
            onClick={handleOk}
          >
            {confirmText ?? '保存'}
          </Button>
        </div>
      }
    >
      <div className="ui-dialog__body" data-testid={testId}>
        {children}
      </div>
    </Modal>
  )
}
