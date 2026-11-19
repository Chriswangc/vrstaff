/**
 * ============================================================
 * AutonomyPanel.tsx — 「自主运行」面板（Super-agent 批次 6 · UX-v4 补齐）
 * ============================================================
 *
 * 观测页「自主运行」页签: 巡检状态 + 投机执行 + Trigger 过滤 + Watchdog 事件流。
 * 数据源 GET /api/observability/autonomy (真实 API, 无演示数据)。
 *
 * ⭐⭐⭐ 三条**硬约束** (2026-11-19 批次 UX-v4 · PRD B-01 / AI 规约 §5):
 *
 *   ① **未知 ≠ 0** —— 投机结果的引用数 `delivery.referenced_count` 恒为 `null`
 *      (交付链未实现) ⇒ 面板显示「未知」。
 *      ⚠️ 显示 0 就是谎报 (真值是"没算出来", 不是"一次都没被引用")。
 *      同理 `counters.judge_hit_rate === null` ⇒ 「未知」(不是 0%)。
 *
 *   ② **不许画成两级漏斗** —— 后端 `task_created` 与 `llm_accepted` 是
 *      **同一个 COUNT** (同一批状态行), 不是漏斗的上下游两级。
 *      ⇒ 面板把两者**合并成一格**, 并标注「同数」。
 *      ⚠️ 画成两级 ⇒ 暗示"二筛采纳了却没建出任务" ⇒ 事实上不存在这个落差。
 *
 *   ③ **前置不满足要讲清楚** —— `TASK_SCHEDULER_ENABLED` 默认关 ⇒ 巡检不跑
 *      ⇒ 投机任务永远停在 PENDING ⇒ 「开关开了」≠「在跑」。
 *      ⇒ `patrol.blockers` 原文必须出现在面板上。
 *
 * ⭐ 降级契约 (spec §7): 后端恒 200, 单源失败以 degraded=true 说真话 ——
 *   degraded 的源显示「取不到」, 不把空数组渲染成"没有事件/漏斗全零"
 *   (「取不到」与「没有」是两件事, fetchState 同款纪律)。
 *
 * ⭐ 无数据显示空态而非演示数据 —— 演示档纪律: 面板真实 API 优先,
 *   这里没有 DemoBadge (不是演示数据, 是真数据暂时为空)。
 */

import { useCallback, useEffect, useState } from 'react'
import { Button, Empty, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import CodePane from './CodePane'
import SemanticTag from './SemanticTag'
import FetchNotice from './FetchNotice'
import { fetchPhase } from './fetchState'
import {
  getAutonomySnapshot,
  type AutonomySnapshot,
  type PatrolStatus,
  type TriggerFunnel,
} from '../api/autonomy'

const SWITCH_LABELS: Record<string, string> = {
  'super_agent.watchdog': '看门狗',
  'super_agent.trigger': 'Trigger 过滤',
  'super_agent.speculative': '投机执行',
  'super_agent.context_budget': '上下文预算',
}

/**
 * ⭐⭐ 漏斗展示顺序与稳定语义键（断言打键, 不打中文文案）。
 *
 * ⚠️ **刻意不含 `task_created`** —— 它与 `llm_accepted` 是同一个 COUNT,
 *   单列一格会被读成漏斗的下一级 (硬约束 ②)。
 *   ⇒ 它被合并进 `llm_accepted` 那格, 并标注「同数」。
 */
const FUNNEL_STEPS: { key: keyof TriggerFunnel; label: string }[] = [
  { key: 'received', label: '收到事件' },
  { key: 'prefilter_passed', label: '预筛通过' },
  { key: 'prefilter_rejected', label: '预筛拒绝' },
  { key: 'llm_accepted', label: '二筛采纳' },
  { key: 'llm_rejected', label: '二筛拒绝' },
  { key: 'llm_pending', label: '待二筛' },
]

function funnelNum(funnel: TriggerFunnel | undefined, key: keyof TriggerFunnel): string {
  if (!funnel) return '—'
  const v = funnel[key]
  return typeof v === 'number' ? String(v) : '—'
}

/**
 * ⭐ 三态布尔 → 文案。**null 是「未知」, 不是「关」**。
 *
 * ⚠️ 这一层是硬约束 ① 的落点: 后端给 `null` 的地方是"算不出来",
 *   前端把它渲染成 0/关 ⇒ 面板就在说一件不成立的事。
 */
function boolLabel(v: boolean | null | undefined, degraded: boolean, on: string, off: string): string {
  if (degraded) return '取不到'
  if (v === null || v === undefined) return '未知'
  return v ? on : off
}

/** 上次巡检时间 —— `null` 的含义是"从没落过心跳"(开关全关期间不落盘), 不是故障。 */
function patrolTimeLabel(patrol: PatrolStatus | undefined): string {
  if (!patrol) return '取不到'
  if (patrol.degraded) return '取不到'
  if (!patrol.last_patrol_at) return '从未巡检'
  return patrol.last_patrol_at.replace('T', ' ').slice(0, 19)
}

export default function AutonomyPanel() {
  const [snapshot, setSnapshot] = useState<AutonomySnapshot | null>(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setSnapshot(await getAutonomySnapshot())
    } catch {
      setSnapshot(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const watchdogDegraded = snapshot?.watchdog?.degraded === true
  const triggerDegraded = snapshot?.trigger?.degraded === true
  const specDegraded = snapshot?.speculative?.degraded === true
  const switchesDegraded = snapshot?.switches?.degraded === true
  const patrol = snapshot?.patrol
  const patrolDegraded = patrol?.degraded === true

  const events = watchdogDegraded ? [] : (snapshot?.watchdog?.events ?? [])
  const tasks = specDegraded ? [] : (snapshot?.speculative?.tasks ?? [])
  const switches = switchesDegraded ? {} : (snapshot?.switches?.values ?? {})

  // ⭐ 相位判定走共享层 fetchPhase —— 「取不到」与「没有」必须可区分,
  //   规则只写一处 (fetchState 纪律; 消费点登记表钉着这里)。
  const watchdogPhase = fetchPhase({
    loading,
    degraded: watchdogDegraded,
    count: events.length,
  })
  const specPhase = fetchPhase({
    loading,
    degraded: specDegraded,
    count: tasks.length,
  })
  const triggerPhase = fetchPhase({ loading, degraded: triggerDegraded })

  // ---------- 投机计数 (硬约束 ①) ----------
  const counters = snapshot?.speculative?.counters
  const delivery = snapshot?.speculative?.delivery
  const judgeHit = counters?.judge_hit ?? 0
  const judgeMiss = counters?.judge_miss ?? 0
  // ⚠️ 判据被调用总次数 = hit + miss —— **前端派生** (后端没有这个字段)。
  //   AI 规约 §2-10: 派生值必须标注来源, 别让第二个人重推。
  const judgeTotal = judgeHit + judgeMiss
  const hitRateLabel =
    counters?.judge_hit_rate == null
      ? '未知'
      : `${(counters.judge_hit_rate * 100).toFixed(1)}%`
  // ⚠️ referenced_count 为 null ⇒ 「未知」。**显示 0 就是谎报**。
  const referencedLabel =
    delivery?.referenced_count == null ? '未知' : `${delivery.referenced_count} 次`

  // ---------- 巡检状态 (硬约束 ③) ----------
  const blockers = patrolDegraded ? [] : (patrol?.blockers ?? [])
  const switchesOn = patrolDegraded ? [] : (patrol?.switches_on ?? [])

  // ⭐ 「事件已收到但二筛没跑」—— 指向巡检/LLM, 不是指向 Trigger 开关。
  const funnel = snapshot?.trigger?.funnel
  const llmNotRun =
    !triggerDegraded &&
    !!funnel &&
    funnel.llm_pending > 0 &&
    funnel.llm_accepted + funnel.llm_rejected === 0

  return (
    <div className="obs-col obs-col--d-flex-fd-col-g-space-4" data-testid="autonomy-panel">
      {/* ============================================================
          巡检状态 —— 四个 super-agent 开关的**共同前置**
          ============================================================ */}
      <div data-testid="autonomy-patrol">
        <div className="obs-block-ai-2 obs-block-ai-2--d-flex-ai-center-g-10-mb-8">
          巡检状态
          {patrolDegraded && <FetchNotice phase="degraded" compact />}
        </div>

        {/* ⚠️ 硬约束 ③: blockers **原文**渲染 (后端已写成人话, 前端不另写一句) */}
        {blockers.length > 0 && (
          <div className="obs-autonomy-blocker" data-testid="autonomy-patrol-blockers" role="status">
            <div className="obs-autonomy-blocker-title" data-testid="autonomy-patrol-blocker-title">
              已开启的机制不会生效：巡检没在跑
            </div>
            {blockers.map((b, i) => (
              <div key={i} className="obs-autonomy-blocker-text" data-testid={`autonomy-blocker-${i}`}>
                {b}
              </div>
            ))}
          </div>
        )}

        <div className="obs-row obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3">
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">巡检</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-patrol-running"
            >
              {boolLabel(patrol?.running, patrolDegraded, '巡检在跑', '巡检没在跑')}
            </div>
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">调度器</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-patrol-scheduler"
            >
              {boolLabel(patrol?.scheduler_enabled, patrolDegraded, '开', '关')}
            </div>
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">上次巡检</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-patrol-last-at"
            >
              {patrolTimeLabel(patrol)}
            </div>
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">上次巡检产出</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-patrol-produced"
            >
              {boolLabel(patrol?.last_patrol_produced, patrolDegraded, '有产出', '无产出')}
            </div>
          </div>
        </div>
        <div className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2" data-testid="autonomy-patrol-switches-on">
          已开启的机制：
          {patrolDegraded
            ? '取不到'
            : switchesOn.length === 0
              ? '四个机制全关'
              : switchesOn.map((k) => SWITCH_LABELS[k] ?? k).join('、')}
        </div>
      </div>

      {/* 机制开关快照（只读; 改开关在管理页） */}
      <div className="obs-row-d obs-row-d--d-flex-g-space-2-ai-center" data-testid="autonomy-switches">
        {Object.entries(SWITCH_LABELS).map(([key, label]) => (
          <span key={key} data-testid={`autonomy-switch-${key}`}>
            <SemanticTag tone="var(--accent-cyan)">
              {label}: {boolLabel(switches[key], switchesDegraded, '开', '关')}
            </SemanticTag>
          </span>
        ))}
        <Button size="small" icon={<ReloadOutlined />} onClick={load} data-testid="autonomy-reload">
          刷新
        </Button>
      </div>

      {/* ============================================================
          投机执行 —— 判据计数 + 交付状态 (硬约束 ①)
          ============================================================ */}
      <div data-testid="autonomy-speculative">
        <div className="obs-block-ai-2 obs-block-ai-2--d-flex-ai-center-g-10-mb-8">
          投机执行
          {specDegraded && <FetchNotice phase="degraded" compact />}
        </div>
        <div className="obs-col obs-col--d-flex-fd-col-g-space-3">
        <div className="obs-row obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3">
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">判据命中</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-spec-judge-hit"
            >
              {specDegraded ? '取不到' : judgeHit}
            </div>
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">判据未命中</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-spec-judge-miss"
            >
              {specDegraded ? '取不到' : judgeMiss}
            </div>
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">判据命中率</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-spec-hit-rate"
            >
              {specDegraded ? '取不到' : hitRateLabel}
            </div>
            {!specDegraded && (
              <div className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2" data-testid="autonomy-spec-judge-total">
                判据被调用 {judgeTotal} 次（前端派生 = 命中 + 未命中）
              </div>
            )}
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">已建投机任务</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-spec-created-total"
            >
              {specDegraded ? '取不到' : (counters?.created_total ?? 0)}
            </div>
          </div>
        </div>

        {/* ⚠️ 硬约束 ①: 引用数为 null ⇒ 「未知」。**显示 0 就是谎报**。 */}
        <div className="obs-row obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3">
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">投机结果被引用</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-spec-referenced-count"
            >
              {specDegraded ? '取不到' : referencedLabel}
            </div>
          </div>
          <div className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3">
            <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">交付状态</div>
            <div
              className="stat-number stat-number--fs-text-stat-fw-600-c-primary"
              data-testid="autonomy-spec-delivery-state"
            >
              {specDegraded
                ? '取不到'
                : delivery?.implemented
                  ? '已交付'
                  : '投机结果暂不交付给用户'}
            </div>
          </div>
        </div>
        {!specDegraded && delivery && !delivery.implemented && (
          <div className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2" data-testid="autonomy-spec-delivery-note">
            {delivery.note}
          </div>
        )}
        {!specDegraded && counters && counters.created_total === 0 && counters.judge_hit_rate !== null && (
          <div className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2" data-testid="autonomy-spec-created-empty">
            判据命中过，但一条投机任务都没建出来
          </div>
        )}
        </div>
      </div>

      {/* ============================================================
          Trigger 过滤 —— **平铺计数**, 不是两级漏斗 (硬约束 ②)
          ============================================================ */}
      <div>
        <div className="obs-block-ai-2 obs-block-ai-2--d-flex-ai-center-g-10-mb-8">
          Trigger 过滤计数
          {triggerPhase === 'degraded' && <FetchNotice phase="degraded" compact />}
        </div>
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
              <div className="stat-number stat-number--fs-text-stat-fw-600-c-primary" data-testid={`autonomy-funnel-value-${s.key}`}>
                {funnelNum(snapshot?.trigger?.funnel, s.key)}
              </div>
              {/* ⚠️ 硬约束 ②: 「建成任务」与「二筛采纳」是**同一个 COUNT**
                  ⇒ 合并成一格并标注同数, 不单列一格 (单列 ⇒ 会被读成漏斗下一级)。 */}
              {s.key === 'llm_accepted' && (
                <div
                  className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2"
                  data-testid="autonomy-funnel-same-count-note"
                >
                  同数：建成任务 {funnelNum(snapshot?.trigger?.funnel, 'task_created')}（同一批行，非两级）
                </div>
              )}
            </div>
          ))}
        </div>
        {llmNotRun && (
          <div className="obs-box-fs-2 obs-box-fs-2--fs-xs-c-muted-mt-2" data-testid="autonomy-funnel-llm-not-run">
            事件已收到但二筛没跑 —— 指向巡检或 LLM，不是指向 Trigger 开关
          </div>
        )}
      </div>

      {/* Watchdog 事件流（代码风格日志, 与 Trace 面板同款形态） */}
      <div>
        <div className="obs-block-ai-2 obs-block-ai-2--d-flex-ai-center-g-10-mb-8">
          Watchdog 事件流
          {watchdogPhase === 'degraded' && <FetchNotice phase="degraded" compact />}
        </div>
        {watchdogPhase !== 'ready' ? (
          <Empty
            description={
              watchdogPhase === 'degraded'
                ? '看门狗数据取不到'
                : '暂无看门狗事件（开关关闭或尚未判罚过）'
            }
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            data-testid="autonomy-watchdog-empty"
          />
        ) : (
          <CodePane
            title="watchdog events"
            style={{ maxHeight: 280 }}
            lines={events.map((e) => {
              const ts = e.created_at?.replace('T', ' ').slice(11, 19) ?? '--:--:--'
              return `${ts}  ${e.task_id}  ${e.from_status}→${e.to_status}  ${e.reason}${e.title ? `  · ${e.title}` : ''}`
            })}
          />
        )}
      </div>

      {/* 投机任务列表 */}
      <div>
        <div className="obs-block-ai-2 obs-block-ai-2--d-flex-ai-center-g-10-mb-8">
          投机任务
          {specDegraded && <FetchNotice phase="degraded" compact />}
        </div>
        <Table
          size="small"
          rowKey="task_id"
          pagination={false}
          loading={specPhase === 'loading'}
          locale={{ emptyText: specPhase === 'degraded' ? '投机数据取不到' : '暂无投机任务（开关关闭或判据未命中）' }}
          dataSource={tasks}
          columns={[
            { title: '标题', dataIndex: 'title', render: (v: string) => <span className="obs-text obs-text--ff-font-mono-fs-12">{v}</span> },
            { title: '状态', dataIndex: 'status', width: 130, render: (v: string, row: { is_active: boolean }) => (
              <SemanticTag tone={row.is_active ? 'var(--accent-cyan)' : 'var(--text-secondary)'}>{v}</SemanticTag>
            ) },
            { title: '受理员工', dataIndex: 'employee_id', width: 110 },
            { title: '创建时间', dataIndex: 'created_at', width: 180, render: (v: string) => (v ?? '').replace('T', ' ').slice(0, 19) },
          ]}
        />
      </div>
    </div>
  )
}
