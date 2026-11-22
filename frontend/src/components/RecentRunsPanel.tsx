/**
 * ============================================================
 * RecentRunsPanel.tsx — 观测页「最近运行」列表 (设计 P2-5 · 2026-11-23)
 * ============================================================
 *
 * ⭐ 数据源是**后端已经有的**端点, 本批不造契约:
 *   `GET /api/traces/recent?limit=N` (backend/app/api/traces.py::recent_traces,
 *    2026-11-19 批次 B2 落地) —— 此前前端**零消费者**。
 *
 * ⭐⭐ 为什么这块必须单独有「取不到」这一态 (与 8-T 同一条纪律):
 *   后端读不出来时返回 `{traces: [], degraded: true}` ——
 *   而「这段时间一次都没跑过」也是 `traces: []` ⇒ 两个状态在数据上**完全一样**。
 *   ⇒ 把空列表直接渲染出来, 就是把一次 SQLite 故障说成「公司今天没跑过」——
 *     而这个面板的用途就是判断"到底跑没跑"。
 *   ⇒ 所以四态必须**互不相同**:
 *     · loading  —— 还在取 (骨架)
 *     · error    —— 请求挂了 (FetchNotice + 重试)
 *     · degraded —— 后端说算不出来 (FetchNotice +「取不到」标记)
 *     · empty    —— **真的**一次都没跑过
 *
 * ⚠️ 字段口径照抄后端 (前端不许自己解释):
 *   · `started_at` 是**第一条** span 的时间 (开始时间);
 *     `created_at` 是 MAX(最后一条) —— 拿来当开始时间是反的。
 *   · `duration_ms` 是**墙钟耗时** (last − first, 秒级粒度),
 *     不是 node/tool/llm 三段耗时的和。
 */

import { useCallback, useEffect, useState } from 'react'
import { Button, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import SemanticTag from './SemanticTag'
import PageEmpty from './PageEmpty'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase, FETCH_NOTICE, UNKNOWN_COUNT_TITLE } from './fetchState'
import FetchNotice from './FetchNotice'
// ⭐ 耗时的写法只有一处 (与 FinOps 面板同一把尺子) —— 不另起一个格式化口径。
import { formatDuration } from './LlmCostPanel'
import {
  getRecentTraces,
  type RecentTraceRow,
  type RecentTracesSnapshot,
} from '../api/traces'

/**
 * ⭐ 真空态的措辞 —— **真的**一次都没跑过时说的话。
 *
 * ⚠️ 这句话只在"真的没有"时出现; 取不到/失败时**不许**用它
 *   (那是把"没取到"说成"没有", 本项目反复禁止的那一类撒谎)。
 */
export const RECENT_RUNS_EMPTY_TEXT = '这段时间一次都没跑过'

/**
 * 状态 → 语义色。
 *
 * ⚠️ 未知状态兜底**中性** (不猜一个彩色出来) —— 后端今天只发 error/ok,
 *   但"前端替后端猜一个颜色"是这套 token 纪律明令禁止的。
 */
export function runStatusTone(status: string | undefined | null): string {
  if (status === 'error') return 'var(--danger)'
  if (status === 'ok') return 'var(--success)'
  return 'var(--text-tertiary)'
}

/** 状态 → 标签文字 (与后端的 error/ok 一一对应)。 */
export function runStatusLabel(status: string | undefined | null): string {
  if (status === 'error') return '错误'
  if (status === 'ok') return '正常'
  return '未知'
}

export default function RecentRunsPanel() {
  const [snapshot, setSnapshot] = useState<RecentTracesSnapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      // ⚠️ 不传 limit ⇒ 用 api 层自己的默认值 (默认档只有**一处**:
      //   组件里再写一遍 20 就是第二份真相源, 改了会漂)。
      setSnapshot(await getRecentTraces())
    } catch (e: any) {
      // ⚠️ 失败时**不许**把数据清成"没有" ⇒ 快照置空 + 说清是取不到。
      setError(e?.message ?? '请求失败')
      setSnapshot(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const degraded = snapshot?.degraded === true
  const rows = snapshot?.traces ?? []
  // ⭐ 首帧还在取时才是 loading; 刷新时**保留**已有列表 (别让表格闪一下消失)。
  const phase = fetchPhase({
    loading: loading && !snapshot,
    error,
    degraded,
    count: rows.length,
  })

  const columns = [
    {
      title: 'run',
      dataIndex: 'run_id',
      key: 'run_id',
      render: (runId: string) => (
        // ⚠️ run_id 可能很长 (uuid) ⇒ 视觉上截断, 但 title 里给全量 (可悬停/读屏)。
        <span className="obs-recent-runs-run" title={runId} data-testid={`recent-run-id-${runId}`}>
          {runId}
        </span>
      ),
    },
    {
      title: '开始时间',
      dataIndex: 'started_at',
      key: 'started_at',
      render: (startedAt: string, row: RecentTraceRow) => (
        <span className="obs-recent-runs-time" data-testid={`recent-run-time-${row.run_id}`}>
          {startedAt}
        </span>
      ),
    },
    {
      title: '耗时',
      dataIndex: 'duration_ms',
      key: 'duration_ms',
      align: 'right' as const,
      render: (ms: number, row: RecentTraceRow) => (
        <span className="obs-recent-runs-num" data-testid={`recent-run-duration-${row.run_id}`}>
          {formatDuration(ms)}
        </span>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (status: string, row: RecentTraceRow) => (
        <span
          data-testid={`recent-run-status-${row.run_id}`}
          data-status={status}
          className="obs-recent-runs-status"
        >
          <SemanticTag tone={runStatusTone(status)}>{runStatusLabel(status)}</SemanticTag>
        </span>
      ),
    },
    {
      title: '错误 span',
      dataIndex: 'errors',
      key: 'errors',
      align: 'right' as const,
      render: (n: number, row: RecentTraceRow) => (
        <span className="obs-recent-runs-num" data-testid={`recent-run-errors-${row.run_id}`}>
          {n}
        </span>
      ),
    },
  ]

  return (
    <section className="obs-recent-runs" data-testid="recent-runs" aria-label="最近运行">
      <div className="obs-recent-runs-head">
        <span className="obs-recent-runs-title">最近运行</span>
        {/* ⭐ 降级时必须**显眼地说出来**: 只给一句"算不出来"还不够 ——
            用户会读成"这会儿没有运行"。这一枚标记用共享层的「取不到」措辞。 */}
        {degraded ? (
          <SemanticTag
            tone="var(--warning)"
            title={FETCH_NOTICE.degraded.hint}
            className="fe-tag-meta-sm"
          >
            {UNKNOWN_COUNT_TITLE}
          </SemanticTag>
        ) : null}
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={load}
          aria-label="刷新最近运行"
          data-testid="recent-runs-refresh"
        >
          刷新
        </Button>
      </div>

      {phase === 'loading' && (
        <div className="skeleton obs-recent-runs-skeleton" data-testid="recent-runs-loading" />
      )}

      {phase === 'error' && (
        <FetchNotice phase="error" error={error} onRetry={load} compact />
      )}

      {phase === 'degraded' && (
        <div data-testid="recent-runs-degraded">
          <FetchNotice phase="degraded" compact />
        </div>
      )}

      {phase === 'empty' && (
        <div className="obs-recent-runs-empty" data-testid="recent-runs-empty">
          <PageEmpty size="panel" description={RECENT_RUNS_EMPTY_TEXT} />
        </div>
      )}

      {phase === 'ready' && (
        <>
          {/* ⚠️ 窄屏 (375px) 放不下五列 ⇒ 容器横向滚动, 而不是把列裁掉
              (裁掉 = 用户看不到"错误 span"这一列 ⇒ 事实表就不完整了)。 */}
          <div className="obs-recent-runs-wrap">
            <Table
              size="small"
              rowKey="run_id"
              pagination={false}
              dataSource={rows}
              // ⭐ 批次 8-T: 必须显式接管空态 (不许落回 antd 默认的「暂无数据」——
              //   那是一句关于现实的断言)。
              locale={{ emptyText: RECENT_RUNS_EMPTY_TEXT }}
              columns={columns}
            />
          </div>
          <div className="obs-recent-runs-caption">
            耗时 = 本次运行的墙钟耗时 (秒级粒度) —— 与节点 / 工具 / LLM 各段耗时之和不是一回事。
          </div>
        </>
      )}
    </section>
  )
}
