/**
 * ============================================================
 * AutonomyReadPolicy.tsx — 投机只读预跑**可用性**（后端批次 B3 新增段）
 * ============================================================
 *
 * ⚠️ 为什么要有这一段（后端 B3 的实测结论）:
 *   投机闸门只放行 risk=READ 的动作, 而 risk 是 **server 级**的
 *   ⇒ 员工名下**没有 READ 档 server** 时, 投机任务拿到的**每个**工具都会被 DENY
 *   ⇒ "投机在跑"其实是个空壳。
 *   ⇒ 面板必须能说清「它在跑, 但跑不出东西」, **不能**显示成「投机一切正常」。
 *
 * ⭐ 三态纪律（这一段全是「不知道就别装知道」的地雷）:
 *   · `usable = false` = 确定**不可用**（该员工名下没有 READ 档 server）
 *   · `usable = null`  = **未知**（读不到扩展源表）, **不是** false
 *   · `allowed_tools = []` = 确定没有可用只读工具; `null` = 未知（未做工具发现）
 *   · 整段缺失（旧后端没有 B3 的段）⇒ **未知**, 不是「不可用」
 *
 * ⭐ 事实表: `risk_counts` 是**后端读当前库**得到的分布（哪个员工名下有几个
 *   READ/WRITE/EXTERNAL/DESTRUCTIVE 档 server）⇒ 原样展示, 前端不自己算。
 */

import type { SpeculativeReadPolicy } from '../api/autonomy'

/** 风险档的展示顺序（与后端 `_RISK_ORDER` 一致）。 */
const RISK_COLUMNS = ['READ', 'WRITE', 'EXTERNAL', 'DESTRUCTIVE'] as const

type RiskCounts = SpeculativeReadPolicy['risk_counts'][string]

/**
 * ⭐ 语气类名**逐字写出来**（不做模板拼接）——
 *   样式层的死规则守卫按"源码里逐字出现"判活 ⇒ 拼接出来的类名会被判成死规则。
 */
const TONE_CLASS: Record<'blocked' | 'ok' | 'unknown', string> = {
  blocked: 'obs-autonomy-readpolicy--blocked',
  ok: 'obs-autonomy-readpolicy--ok',
  unknown: 'obs-autonomy-readpolicy--unknown',
}

export default function AutonomyReadPolicy({
  policy,
  degraded,
  retired,
}: {
  policy: SpeculativeReadPolicy | undefined
  degraded: boolean
  /** ⭐ 切片 1.8-c：投机执行机制已退役（随旧编排删除）⇒ 显示「已退役」而不是「未知」。 */
  retired?: boolean
}) {
  const policyDegraded = degraded || policy?.degraded === true

  /**
   * ⭐ 状态三态: 取不到 / 未知 / 可用 / 跑不出东西。
   *
   * ⚠️ 「未知」与「跑不出东西」**必须**分开: 前者是读不到, 后者是读到了且为否。
   */
  const status = policyDegraded
    ? '取不到'
    : retired
      ? '已退役'
      : !policy
        ? '未知'
        : policy.usable === null
          ? '未知'
          : policy.usable
            ? '可用'
            : '跑不出东西'

  const statusTone = policyDegraded
    ? 'unknown'
    : retired
      ? 'unknown'
      : !policy || policy.usable === null
        ? 'unknown'
        : policy.usable
          ? 'ok'
          : 'blocked'

  const title = policyDegraded
    ? '投机只读预跑可用性：取不到'
    : retired
      ? '投机只读预跑可用性：机制已退役'
      : !policy
        ? '投机只读预跑可用性：未知'
        : policy.usable === null
          ? '投机只读预跑可用性：未知'
          : policy.usable
            ? '投机只读预跑可用性：可用'
            : '投机在跑，但它没有只读工具，跑不出东西'

  /** 说明行：后端原文优先，前端不另编事实。 */
  const reason = policyDegraded
    ? '只读预跑诊断取不到（扩展源表读不出来）'
    : retired
      ? '投机执行已随旧编排退役 ⇒ 这条诊断不再有事实来源'
      : !policy
        ? '后端未返回只读预跑诊断（B3 口径）⇒ 未知，不是不可用'
        : policy.usable === null
          ? '后端读不到扩展源表 ⇒ 未知，不是不可用'
          : null

  /** 可用只读工具：`[]` = 确定没有；`null` = 未知。 */
  const toolsLabel = !policy
    ? '未知'
    : policy.allowed_tools === null
      ? '未知（未做工具发现）'
      : policy.allowed_tools.length === 0
        ? '确定没有'
        : policy.allowed_tools.join('、')

  const rows = Object.entries(policy?.risk_counts ?? {})

  return (
    <div
      className={`obs-autonomy-readpolicy ${TONE_CLASS[statusTone]}`}
      data-testid="autonomy-spec-readpolicy"
      role="status"
    >
      <div className="obs-autonomy-readpolicy-title" data-testid="autonomy-spec-readpolicy-title">
        {title}
      </div>

      {reason && (
        <div className="obs-autonomy-readpolicy-text" data-testid="autonomy-spec-readpolicy-reason">
          {reason}
        </div>
      )}

      {/* ⚠️ 后端原文（人话）—— 直接展示, 前端不另写一句 */}
      {policy?.blocked_reason && (
        <div
          className="obs-autonomy-readpolicy-text"
          data-testid="autonomy-spec-readpolicy-blocked-reason"
        >
          {policy.blocked_reason}
        </div>
      )}

      <div className="obs-autonomy-readpolicy-row">
        <div className="obs-metric-card">
          <div className="workforce-metric-label">只读预跑</div>
          <div
            className="stat-number workforce-metric-value-stat"
            data-testid="autonomy-spec-readpolicy-status"
          >
            {status}
          </div>
        </div>
        <div className="obs-metric-card">
          <div className="workforce-metric-label">可用只读工具</div>
          <div
            className="stat-number workforce-metric-value-stat"
            data-testid="autonomy-spec-readpolicy-tools"
          >
            {toolsLabel}
          </div>
        </div>
      </div>

      {/* ---------- 事实表: 员工名下 server 的风险档分布 ---------- */}
      {rows.length > 0 ? (
        <div className="obs-autonomy-facts-wrap">
          <table className="obs-autonomy-facts" data-testid="autonomy-spec-readpolicy-facts">
            <caption className="obs-autonomy-facts-caption">
              投机受理员工名下 server 的风险档分布（后端读当前库的实况）
            </caption>
            <thead>
              <tr>
                <th scope="col">员工</th>
                {RISK_COLUMNS.map((c) => (
                  <th key={c} scope="col">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(([employee, counts]) => (
                <tr key={employee} data-testid={`autonomy-spec-readpolicy-facts-${employee}`}>
                  <th scope="row">{employee}</th>
                  {RISK_COLUMNS.map((c) => (
                    <td key={c}>{counts?.[c as keyof RiskCounts] ?? '—'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="obs-autonomy-readpolicy-text" data-testid="autonomy-spec-readpolicy-facts-empty">
          {policyDegraded ? '风险档分布取不到' : '没有风险档事实（投机判据覆盖不到任何员工）'}
        </div>
      )}
    </div>
  )
}
