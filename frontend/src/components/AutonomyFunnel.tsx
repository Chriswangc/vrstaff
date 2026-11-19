/**
 * ============================================================
 * AutonomyFunnel.tsx — 「Trigger 过滤计数」段（后端批次 B3 口径）
 * ============================================================
 *
 * ⚠️⚠️ **口径变更**（后端批次 B3 · commit de4c89a · `be/b3-funnel-2026-11-19`）:
 *
 *   ① `llm_accepted` = **二筛采纳**的行数 = 建成任务 + 建任务失败（值只增不减）
 *   ② `task_created`  = **真建出任务**的行数（ACCEPTED 且带 task_id）
 *      ⇒ 两者**不再是同一个数** ⇒ 这里画的是一段**真漏斗**。
 *      ⚠️ B3 之前画不了：两个桶是同一个 COUNT，并排画成两级会暗示
 *        「二筛采纳了却没建出任务」⇒ 那个落差当时**并不存在**。
 *   ③ `prefilter_rejected` = 只算**从没进过二筛**的行
 *      ⇒ 预筛通过率**现在**可以画了（此前是假的：二筛拒绝的行被重复计进预筛拒绝）。
 *
 * ⭐ 三态纪律（本段最容易把「不知道」装成「没有」）:
 *   · B3 未合并的后端**不返回** `task_create_failed` / `skipped_other`
 *     ⇒ 缺失即**未知** ⇒ 显示「—」，不是 0（「没发生过」是另一件事）。
 *   · `received = 0` ⇒ 通过率的分母是 0 ⇒ 显示「—」，不是 0%。
 *   · 源降级（degraded）⇒ 整段显示「取不到」，不把空对象渲染成「漏斗全零」。
 *
 * ⚠️ AI 应用工程师《数据形态规约》§1.3 对 `llm_accepted` / `task_created` 的
 *   措辞写于**旧口径**下，已过时 ⇒ 以本文件为准。
 */

import type { TriggerFunnel } from '../api/autonomy'

/**
 * ⭐ 计数格的顺序 = 事件从进来到出來的顺序。
 *
 * ⚠️ `task_created` 与 `task_create_failed` 是 **B3 之后**才成立的**两级**:
 *   二筛采纳 = 建成任务 + 建任务失败 ⇒ 三个数必须一起看，差值才闭合。
 */
const FUNNEL_STEPS: { key: keyof TriggerFunnel; label: string }[] = [
  { key: 'received', label: '收到事件' },
  { key: 'prefilter_passed', label: '预筛通过' },
  { key: 'prefilter_rejected', label: '预筛拒绝' },
  { key: 'llm_accepted', label: '二筛采纳' },
  { key: 'task_created', label: '建成任务' },
  { key: 'task_create_failed', label: '建任务失败' },
  { key: 'llm_rejected', label: '二筛拒绝' },
  { key: 'llm_pending', label: '待二筛' },
  { key: 'skipped_other', label: '跳过·其他' },
]

/**
 * 取一个桶的计数。
 *
 * ⚠️ 桶**不存在**（旧后端）或不是数字 ⇒ 「—」（未知），**不是 0**。
 */
function funnelNum(funnel: TriggerFunnel | undefined, key: keyof TriggerFunnel): string {
  if (!funnel) return '—'
  const v = funnel[key]
  return typeof v === 'number' ? String(v) : '—'
}

/** 取一个桶的数值（不存在 ⇒ null = 未知）。 */
function bucket(funnel: TriggerFunnel | undefined, key: keyof TriggerFunnel): number | null {
  const v = funnel?.[key]
  return typeof v === 'number' ? v : null
}

export default function AutonomyFunnel({
  funnel,
  degraded,
}: {
  funnel: TriggerFunnel | undefined
  degraded: boolean
}) {
  const received = bucket(funnel, 'received')
  const prefilterPassed = bucket(funnel, 'prefilter_passed')
  const accepted = bucket(funnel, 'llm_accepted')
  const created = bucket(funnel, 'task_created')
  const createFailed = bucket(funnel, 'task_create_failed')

  /**
   * ⭐ 预筛通过率 —— **前端派生**（后端没有这个字段）。
   *   AI 规约 §2-10: 派生值必须标注来源，别让第二个人重推。
   * ⚠️ 分母为 0 ⇒ 「—」，不是 0%（0/0 不是 0）。
   */
  const passRate =
    received !== null && received > 0 && prefilterPassed !== null
      ? `${((prefilterPassed / received) * 100).toFixed(1)}%`
      : '—'
  const passRateHint =
    received === null
      ? '分母取不到'
      : received === 0
        ? '分母为 0（没有事件可算）'
        : '前端派生 = 预筛通过 ÷ 收到事件'

  /** ⭐ 「事件已收到但二筛没跑」—— 指向巡检/LLM，不是指向 Trigger 开关。 */
  const llmNotRun =
    !degraded &&
    received !== null &&
    received > 0 &&
    bucket(funnel, 'llm_pending') !== null &&
    (bucket(funnel, 'llm_pending') as number) > 0 &&
    (bucket(funnel, 'llm_accepted') ?? 0) + (bucket(funnel, 'llm_rejected') ?? 0) === 0

  /** 差值 = 二筛采纳 − 建成任务（应当等于建任务失败桶）。 */
  const diff = accepted !== null && created !== null ? accepted - created : null
  const canReconcile = accepted !== null && created !== null && createFailed !== null
  const diffNote =
    diff === null
      ? ''
      : diff > 0
        ? `差额 ${diff} 条：二筛采纳了但没建出任务（建任务失败 ${createFailed}）`
        : diff === 0
          ? '二筛采纳的都建出任务了（建任务失败 0）'
          : `⚠️ 采纳 ${accepted} 少于建成 ${created} —— 与后端口径不符，请查数据`
  /** 差值与后端桶不一致 = 数据异常（后端恒等式③被打破）⇒ 必须说出来，不能悄悄抹平。 */
  const anomaly = canReconcile && diff !== null && diff !== createFailed

  return (
    <div data-testid="autonomy-funnel-section">
      <div
        /* F1: 此前的 130px 类没有 CSS 规则(codemod 丢失) ⇒ 漏斗退化成堆叠块;
           并入 180px 指标卡网格(与 trace/golden 同一条规则) */
        className="obs-row obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3"
        data-testid="autonomy-funnel"
        role="list"
        aria-label="Trigger 过滤计数"
      >
        {FUNNEL_STEPS.map((s) => (
          <div
            key={s.key}
            data-testid={`autonomy-funnel-${s.key}`}
            data-funnel-cell={s.key}
            role="listitem"
            className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3"
          >
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">{s.label}</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid={`autonomy-funnel-value-${s.key}`}
            >
              {funnelNum(funnel, s.key)}
            </div>
            {/* ⭐ 预筛通过率 —— B3 之后 `prefilter_rejected` 才可信 ⇒ 现在能画了 */}
            {s.key === 'prefilter_passed' && (
              <div
                className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2"
                data-testid="autonomy-funnel-pass-rate"
              >
                通过率 {passRate}（{passRateHint}）
              </div>
            )}
          </div>
        ))}
      </div>

      {/* ============================================================
          真漏斗: 二筛采纳 → 建成任务（B3 之前这两个数相同，画不出来）
          ============================================================ */}
      {canReconcile ? (
        <div
          className="obs-autonomy-flow"
          role="group"
          aria-label="二筛采纳到建成任务的漏斗"
          data-testid="autonomy-funnel-flow"
        >
          <div className="obs-autonomy-flow-stage">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">二筛采纳</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-funnel-flow-accepted"
            >
              {accepted}
            </div>
          </div>
          <span className="obs-autonomy-flow-arrow" aria-hidden="true">
            →
          </span>
          <div className="obs-autonomy-flow-stage">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">建成任务</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-funnel-flow-created"
            >
              {created}
            </div>
          </div>
          <div className="obs-autonomy-flow-note" data-testid="autonomy-funnel-flow-note">
            {diffNote}
          </div>
          {anomaly && (
            <div
              className="obs-autonomy-flow-anomaly"
              data-testid="autonomy-funnel-flow-anomaly"
            >
              ⚠️ 差额 {diff} 与后端「建任务失败」桶 {createFailed} 不一致 —— 数据异常
            </div>
          )}
        </div>
      ) : (
        /* ⚠️ 旧后端（B3 未合并）不返回建任务失败桶 ⇒ **不能**对账，也不能说"都建出来了" */
        <div className="obs-autonomy-flow-note" data-testid="autonomy-funnel-flow-unknown">
          口径未更新：后端未返回「建任务失败」桶 ⇒ 无法对账「二筛采纳」与「建成任务」
        </div>
      )}

      {llmNotRun && (
        <div
          className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2"
          data-testid="autonomy-funnel-llm-not-run"
        >
          事件已收到但二筛没跑 —— 指向巡检或 LLM，不是指向 Trigger 开关
        </div>
      )}
    </div>
  )
}
