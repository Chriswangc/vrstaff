/**
 * ============================================================
 * MigrationNotice.tsx — 切片 1 的「迁移态」提示
 * ============================================================
 *
 * ⭐ 为什么要有这个组件：切片 1 把名册 / 任务台 / 审批中心 / 办公室
 *   显式停用（后端回 503 + 迁移标记，决策 71）。
 *   没有它，界面只有两条路：
 *     · 弹错误框 ⇒ 用户以为系统坏了（其实是在升级）；
 *     · 渲染空列表 ⇒ 用户以为「没有待办」（那是在撒谎）。
 *   ⇒ 迁移态必须**显式摆出来**。
 *
 * ⚠️ 与「故障」严格分开：本组件只在 `store.migration` 非空时出现，
 *   真故障仍走各域自己的错误位 ⇒ 「升级中」不会被演成「坏了」，
 *   也不会被演成「没事」。
 *
 * ⚠️ 只说**切片**，不说「稍后就好」：我们不知道什么时候恢复，
 *   只知道在哪个切片恢复 ⇒ 说了时间就是许诺。
 */

import { migrationText, type MigrationInfo } from '../api/migration'

export default function MigrationNotice({
  info,
  compact = false,
}: {
  info: MigrationInfo
  /** 紧凑模式：放进已有面板里（一行横幅），否则是一块独立说明 */
  compact?: boolean
}) {
  return (
    <div
      className={compact ? 'migration-notice migration-notice--compact' : 'migration-notice'}
      data-testid="migration-notice"
      role="status"
    >
      <span className="migration-notice-title" data-testid="migration-notice-title">
        功能升级中
      </span>
      <span className="migration-notice-detail">{migrationText(info)}</span>
    </div>
  )
}
