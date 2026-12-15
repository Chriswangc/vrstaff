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
 *   ② **漏斗只画真漏斗** —— ⚠️⚠️ **本条在 2026-11-19 后端批次 B3 后已变更**:
 *      B3 之前 `task_created` 与 `llm_accepted` 是**同一个 COUNT** ⇒ 画成两级
 *      会暗示"二筛采纳了却没建出任务" ⇒ 那时**不许**画两级（合并成一格 + 标「同数」）。
 *      B3 之后（commit de4c89a）: `llm_accepted` = 二筛采纳, `task_created` = 真建出任务,
 *      差值 = 新增桶 `task_create_failed` ⇒ **可以**画真漏斗了, 差值必须闭合。
 *      ⇒ 现在画的是: 二筛采纳 → 建成任务, 差额 = 建任务失败。
 *      ⚠️ 「同数」那条说明**已删除** —— 它在 B3 之后是**错的**。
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
import AutonomyFunnel from './AutonomyFunnel'
import AutonomyReadPolicy from './AutonomyReadPolicy'
import { fetchPhase } from './fetchState'
import {
  getAutonomySnapshot,
  type AutonomySnapshot,
  type PatrolStatus,
  type TriggerFunnel,
} from '../api/autonomy'

const SWITCH_LABELS: Record<string, string> = {
  'super_agent.watchdog': '看门狗',
  // ⚠️ 切片 3：`super_agent.trigger` 已随规约决策 39 退役（收件箱与 LLM 二筛
  //   删除 ⇒ 那个开关零读者）⇒ 连同标签一起摘掉（假旋钮比不展示更误导）。
  'super_agent.context_budget': '上下文预算',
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
  // ⭐ 2026-12-16 评审修复: 整包请求失败的 error 态 —— 此前 catch 只置
  //   snapshot=null, 各 degraded 位是 false ⇒ 相位判成 'empty' ⇒ 把「取不到」
  //   渲染成「暂无看门狗事件 / 暂无投机任务」(违反本文件登记过的
  //   degraded≠空 口径)。失败 ⇒ 一律按 degraded 渲染。
  const [loadError, setLoadError] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setSnapshot(await getAutonomySnapshot())
      setLoadError(false)
    } catch {
      setSnapshot(null)
      setLoadError(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const watchdogDegraded = loadError || snapshot?.watchdog?.degraded === true
  const triggerDegraded = loadError || snapshot?.trigger?.degraded === true
  const specDegraded = loadError || snapshot?.speculative?.degraded === true
  const switchesDegraded = loadError || snapshot?.switches?.degraded === true
  const patrol = snapshot?.patrol
  const patrolDegraded = loadError || patrol?.degraded === true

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
  // ⭐ 切片 1.8-c：投机执行**随旧编排退役**。后端用 `retired=true` 明说
  //   「机制不存在」—— 与「取不到(degraded)」和「没有(0)」是三件事。
  //   ⇒ 这里既不能显示 0（谎报：它压根没跑过），也不能显示「取不到」
  //     （那说的是"读不出来"，而这里读得很清楚）。
  const specRetired = snapshot?.speculative?.retired === true
  const judgeHit = counters?.judge_hit ?? null
  const judgeMiss = counters?.judge_miss ?? null
  // ⚠️ 判据被调用总次数 = hit + miss —— **前端派生** (后端没有这个字段)。
  //   AI 规约 §2-10: 派生值必须标注来源, 别让第二个人重推。
  const judgeTotal = judgeHit == null || judgeMiss == null ? null : judgeHit + judgeMiss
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

  // ---------- Trigger 漏斗 (B3 口径; 真漏斗渲染在 AutonomyFunnel 里) ----------
  const funnel = snapshot?.trigger?.funnel
  // ⭐ 切片 3（规约决策 39）：Trigger 两级过滤**已退役** ⇒
  //   「机制不存在」与「读不出来(degraded)」与「一条都没进(0)」是三件事。
  //   ⇒ 退役时**不画漏斗**（画出来就是一堆 0 ⇒ 谎报），只说退役 + 原因。
  const triggerRetired = snapshot?.trigger?.retired === true

  // ---------- 投机只读预跑可用性 (B3 新增段; 三态渲染在 AutonomyReadPolicy 里) ----------
  const readPolicy = snapshot?.speculative?.read_policy

  return (
    <div className="workforce-obs-column" data-testid="autonomy-panel">
      {/* ============================================================
          巡检状态 —— 四个 super-agent 开关的**共同前置**
          ============================================================ */}
      <div data-testid="autonomy-patrol">
        <div className="workforce-obs-section-head">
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

        <div className="workforce-metric-grid">
          <div className="obs-metric-card">
            <div className="workforce-metric-label">巡检</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-patrol-running"
            >
              {boolLabel(patrol?.running, patrolDegraded, '巡检在跑', '巡检没在跑')}
            </div>
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">调度器</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-patrol-scheduler"
            >
              {boolLabel(patrol?.scheduler_enabled, patrolDegraded, '开', '关')}
            </div>
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">上次巡检</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-patrol-last-at"
            >
              {patrolTimeLabel(patrol)}
            </div>
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">上次巡检产出</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-patrol-produced"
            >
              {boolLabel(patrol?.last_patrol_produced, patrolDegraded, '有产出', '无产出')}
            </div>
          </div>
        </div>
        <div className="workforce-metric-caption" data-testid="autonomy-patrol-switches-on">
          已开启的机制：
          {patrolDegraded
            ? '取不到'
            : switchesOn.length === 0
              ? '全部机制全关'
              : switchesOn.map((k) => SWITCH_LABELS[k] ?? k).join('、')}
        </div>
      </div>

      {/* 机制开关快照（只读; 改开关在管理页） */}
      <div className="workforce-switch-row" data-testid="autonomy-switches">
        {Object.entries(SWITCH_LABELS).map(([key, label]) => (
          <span key={key} data-testid={`autonomy-switch-${key}`}>
            <SemanticTag tone="var(--accent-cyan)" variant="dot">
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
        <div className="workforce-obs-section-head">
          投机执行
          {specDegraded && <FetchNotice phase="degraded" compact />}
          {specRetired && (
            <span className="workforce-metric-caption" data-testid="autonomy-spec-retired">
              {snapshot?.speculative?.reason || '机制已退役'}
            </span>
          )}
        </div>
        <div className="workforce-obs-funnel-column">
        <div className="workforce-metric-grid">
          <div className="obs-metric-card">
            <div className="workforce-metric-label">判据命中</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-spec-judge-hit"
            >
              {specDegraded ? '取不到' : specRetired ? '已退役' : (judgeHit ?? '未知')}
            </div>
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">判据未命中</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-spec-judge-miss"
            >
              {specDegraded ? '取不到' : specRetired ? '已退役' : (judgeMiss ?? '未知')}
            </div>
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">判据命中率</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-spec-hit-rate"
            >
              {specDegraded ? '取不到' : specRetired ? '已退役' : hitRateLabel}
            </div>
            {!specDegraded && (
              <div className="workforce-metric-caption" data-testid="autonomy-spec-judge-total">
                {judgeTotal == null
                  ? '判据被调用次数未知'
                  : `判据被调用 ${judgeTotal} 次（前端派生 = 命中 + 未命中）`}
              </div>
            )}
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">已建投机任务</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-spec-created-total"
            >
              {specDegraded ? '取不到' : specRetired ? '已退役' : (counters?.created_total ?? '未知')}
            </div>
          </div>
        </div>

        {/* ⚠️ 硬约束 ①: 引用数为 null ⇒ 「未知」。**显示 0 就是谎报**。 */}
        <div className="workforce-metric-grid">
          <div className="obs-metric-card">
            <div className="workforce-metric-label">投机结果被引用</div>
            <div
              className="stat-number workforce-metric-value-stat"
              data-testid="autonomy-spec-referenced-count"
            >
              {specDegraded ? '取不到' : specRetired ? '已退役' : referencedLabel}
            </div>
          </div>
          <div className="obs-metric-card">
            <div className="workforce-metric-label">交付状态</div>
            <div
              className="stat-number workforce-metric-value-stat"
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
          <div className="workforce-metric-caption" data-testid="autonomy-spec-delivery-note">
            {delivery.note}
          </div>
        )}

        {/* ============================================================
            只读预跑可用性 —— 「投机在跑」到底跑不跑得出东西 (B3 新增段)
            ⚠️ 这一块的作用是**防**面板显示成「投机一切正常」:
              投机闸门只放行 READ 档动作, 而 risk 是 server 级的 ⇒
              员工名下没有 READ 档 server 时, 每个工具都会被 DENY。
            ============================================================ */}
        <AutonomyReadPolicy policy={readPolicy} degraded={specDegraded} retired={specRetired} />
        {!specDegraded &&
          !specRetired &&
          counters &&
          counters.created_total === 0 &&
          counters.judge_hit_rate !== null && (
          <div className="workforce-metric-caption" data-testid="autonomy-spec-created-empty">
            判据命中过，但一条投机任务都没建出来
          </div>
        )}
        </div>
      </div>

      {/* ============================================================
          Trigger 过滤 —— 真漏斗 (硬约束 ② · B3 口径)
          ============================================================ */}
      <div>
        <div className="workforce-obs-section-head">
          Trigger 过滤计数
          {triggerPhase === 'degraded' && <FetchNotice phase="degraded" compact />}
          {triggerRetired && (
            <span className="workforce-metric-caption" data-testid="autonomy-trigger-retired">
              {snapshot?.trigger?.reason || '机制已退役'}
            </span>
          )}
        </div>
        {triggerRetired ? (
          <div className="workforce-metric-caption" data-testid="autonomy-trigger-retired-note">
            Trigger 两级过滤已退役（事件入口只留一条：webhook 验签 + 去重 → 建任务）。
          </div>
        ) : (
          <AutonomyFunnel funnel={funnel as TriggerFunnel | undefined} degraded={triggerDegraded} />
        )}
      </div>

      {/* Watchdog 事件流（代码风格日志, 与 Trace 面板同款形态） */}
      <div>
        <div className="workforce-obs-section-head">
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
            className="fe-code-cap-280"
            lines={events.map((e) => {
              const ts = e.created_at?.replace('T', ' ').slice(11, 19) ?? '--:--:--'
              return `${ts}  ${e.task_id}  ${e.from_status}→${e.to_status}  ${e.reason}${e.title ? `  · ${e.title}` : ''}`
            })}
          />
        )}
      </div>

      {/* 投机任务列表 */}
      <div>
        <div className="workforce-obs-section-head">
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
            { title: '标题', dataIndex: 'title', render: (v: string) => <span className="workforce-obs-mono-cell">{v}</span> },
            { title: '状态', dataIndex: 'status', width: 130, render: (v: string, row: { is_active: boolean }) => (
              <SemanticTag tone={row.is_active ? 'var(--accent-cyan)' : 'var(--text-secondary)'} variant="dot">{v}</SemanticTag>
            ) },
            { title: '受理员工', dataIndex: 'employee_id', width: 110 },
            { title: '创建时间', dataIndex: 'created_at', width: 180, render: (v: string) => (v ?? '').replace('T', ' ').slice(0, 19) },
          ]}
        />
      </div>
    </div>
  )
}
