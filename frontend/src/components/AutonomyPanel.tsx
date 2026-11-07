/**
 * AutonomyPanel.tsx — 「自主运行」面板（Super-agent 批次 6）
 *
 * 观测页新增页签: Watchdog 事件流 + Trigger 过滤漏斗 + 投机任务列表 +
 * 机制开关快照。数据源 GET /api/observability/autonomy (真实 API, 无演示数据)。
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
  type TriggerFunnel,
} from '../api/autonomy'

const SWITCH_LABELS: Record<string, string> = {
  'super_agent.watchdog': '看门狗',
  'super_agent.trigger': 'Trigger 过滤',
  'super_agent.speculative': '投机执行',
  'super_agent.context_budget': '上下文预算',
}

/** 漏斗展示顺序与稳定语义键（断言打键, 不打中文文案） */
const FUNNEL_STEPS: { key: keyof TriggerFunnel; label: string }[] = [
  { key: 'received', label: '收到事件' },
  { key: 'prefilter_passed', label: '预筛通过' },
  { key: 'prefilter_rejected', label: '预筛拒绝' },
  { key: 'llm_accepted', label: '二筛采纳' },
  { key: 'llm_rejected', label: '二筛拒绝' },
  { key: 'llm_pending', label: '待二筛' },
  { key: 'task_created', label: '建成任务' },
]

function funnelNum(funnel: TriggerFunnel | undefined, key: keyof TriggerFunnel): string {
  if (!funnel) return '—'
  const v = funnel[key]
  return typeof v === 'number' ? String(v) : '—'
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
  const events = watchdogDegraded ? [] : (snapshot?.watchdog?.events ?? [])
  const tasks = specDegraded ? [] : (snapshot?.speculative?.tasks ?? [])
  const switches = snapshot?.switches?.degraded ? {} : (snapshot?.switches?.values ?? {})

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

  return (
    <div className="obs-col obs-col--d-flex-fd-col-g-space-4" data-testid="autonomy-panel">
      {/* 机制开关快照（只读; 改开关在管理页） */}
      <div className="obs-row-d obs-row-d--d-flex-g-space-2-ai-center" data-testid="autonomy-switches">
        {Object.entries(SWITCH_LABELS).map(([key, label]) => (
          <span key={key} data-testid={`autonomy-switch-${key}`}>
            <SemanticTag tone="var(--accent-cyan)">
              {label}: {switches[key] === true ? '开' : '关'}
            </SemanticTag>
          </span>
        ))}
        <Button size="small" icon={<ReloadOutlined />} onClick={load} data-testid="autonomy-reload">
          刷新
        </Button>
      </div>

      {/* Trigger 过滤漏斗 */}
      <div>
        <div className="obs-block-ai-2 obs-block-ai-2--d-flex-ai-center-g-10-mb-8">
          Trigger 过滤漏斗
          {triggerPhase === 'degraded' && <FetchNotice phase="degraded" compact />}
        </div>
        <div
          /* F1: 此前的 130px 类没有 CSS 规则(codemod 丢失) ⇒ 漏斗退化成堆叠块;
             并入 180px 指标卡网格(与 trace/golden 同一条规则) */
          className="obs-row obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3"
          data-testid="autonomy-funnel"
        >
          {FUNNEL_STEPS.map((s) => (
            <div
              key={s.key}
              data-testid={`autonomy-funnel-${s.key}`}
              className="obs-box-p obs-box-p--p-10px-14px-bg-bg-canvas-bd-1px-solid-var-border-ckd1a3"
            >
              <div className="obs-box-fs obs-box-fs--fs-xs-c-muted-mb-4">{s.label}</div>
              <div className="stat-number stat-number--fs-text-stat-fw-600-c-primary" data-testid={`autonomy-funnel-value-${s.key}`}>
                {funnelNum(snapshot?.trigger?.funnel, s.key)}
              </div>
            </div>
          ))}
        </div>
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
