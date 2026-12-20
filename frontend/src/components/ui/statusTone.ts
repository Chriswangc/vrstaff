/**
 * ============================================================
 * ui/statusTone.ts — 业务状态码 → 标签色档 (照搬 DocCRM 的 StatusTag 分档)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md 决策 13 (CRM 规则照搬):
 *   DocCRM 的 StatusTag 按状态码的**集合归属**选色, 不按前缀猜。
 *   同一个词在不同业务里含义可能不同 (PENDING 在审批里是「等我处理」= 警示;
 *   在别处是中性), 所以这里登记的是 DocCRM 的那套归属, 新业务要改分档
 *   就改这里, 别在页面里散着写三元表达式。
 *
 * ⚠️ 没登记的状态码: 空值 → default; 其余 → primary (DocCRM 同款)。
 */

export type StatusTone = 'primary' | 'success' | 'warning' | 'danger' | 'default'

const SUCCESS = new Set(['WON', 'COMPLETED', 'ACTIVE', 'QUALIFIED', 'SIGNED', 'ACCEPTED', 'PAID', 'RECEIVED'])
const DANGER = new Set(['LOST', 'INVALID', 'HIGH', 'OVERDUE', 'REJECTED', 'VOID'])
const WARNING = new Set(['MEDIUM', 'PENDING', 'AT_RISK', 'WAITING'])
const NEUTRAL = new Set(['CONVERTED', 'CANCELLED', 'INACTIVE', 'EXPIRED', 'REVERSED'])

/** 状态码 → 色档。大小写不敏感; null / undefined / 空串 → default。 */
export function resolveStatusTone(status: string | null | undefined): StatusTone {
  const key = (status ?? '').trim().toUpperCase()
  if (!key) return 'default'
  if (SUCCESS.has(key)) return 'success'
  if (DANGER.has(key)) return 'danger'
  if (WARNING.has(key)) return 'warning'
  if (NEUTRAL.has(key)) return 'default'
  return 'primary'
}

/** 审批结论的色档 (DocCRM ApprovalStatusTag 同款): 通过 / 驳回 / 待处理 / 其余中性。 */
export function resolveApprovalTone(status: string | null | undefined): StatusTone {
  const key = (status ?? '').trim().toUpperCase()
  if (key === 'APPROVED') return 'success'
  if (key === 'REJECTED') return 'danger'
  if (key === 'PENDING') return 'warning'
  return 'default'
}
