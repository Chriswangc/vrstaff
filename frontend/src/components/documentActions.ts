/**
 * ============================================================
 * documentActions.ts — 文档删除动作 (表格与详情面板共用)
 * ============================================================
 *
 * ⭐ 为什么抽出来: 删除文档有**两处**入口 (总表的删除按钮 / 单文档详情页的
 *   删除按钮)。两处各写一份确认弹窗, 就会出现"一处能删一处不能删"或
 *   提示文案不一致 —— 而删除会连带清理向量分块、图谱节点并重建 BM25 索引,
 *   是不可逆操作, 两处的后果描述必须一字不差。
 *
 * ⭐ 做成 hook 而不是普通函数: AntD 的 `App.useApp()` 是 **hook**
 *   (它订阅 AntApp 的 context), 在普通函数里调用会违反 Hooks 规则。
 */

import { App as AntApp } from 'antd'
import { useDocumentsStore } from '../stores/documents'
import type { ImportedDocument } from '../api/documents'

/**
 * 返回一个"删除这份文档"的回调 (带二次确认)。
 * ⚠️ 导入中的文档不可删 —— 那时索引还没建完, 半成品会被留在线上。
 */
export function useDeleteDocument() {
  const { message, modal } = AntApp.useApp()
  const remove = useDocumentsStore((s) => s.remove)

  return (doc: ImportedDocument) => {
    if (doc.status === 'processing') {
      message.warning('该文档正在导入中，请等待完成后再删除')
      return
    }
    modal.confirm({
      title: '删除文档',
      content: `确定删除「${doc.name}」？将同时清理向量分块、图谱 Document 节点并重建 BM25 索引。`,
      okText: '删除',
      okType: 'danger',
      onOk: async () => {
        try {
          await remove(doc.id)
          message.success('已删除')
        } catch (e: any) {
          // ⭐ 2026-12-16 评审修复: 删除失败不许弹「已删除」 —— 报错并保持弹窗
          //   (删除没成功, 不该当成功收场)。
          message.error(e?.message || '删除失败')
          throw e
        }
      },
    })
  }
}
