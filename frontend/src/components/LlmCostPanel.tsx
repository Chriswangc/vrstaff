/**
 * LlmCostPanel.tsx — 大盘的 LLM 成本账目面板 (方案 D4 可观测四层 · 前端侧)
 *
 * ⭐ 这个面板要回答的是一个**具体**问题: "钱烧在哪儿了"。
 *   不是"跑了多少次" —— 那是次数; 是"哪个节点在烧" —— 那才是可以下手的地方。
 *   所以主体是一张**按节点聚合**的账目表, 而不是几个总数 KPI。
 *
 * ⚠️ 三条"不许撒谎"的纪律 (与后端口径一一对应):
 *   1. token 用量里混了**估算值**时, 必须挂"估算"角标 ——
 *      把估算当精确展示, 比不展示更糟 (后端 aggregate_traces 的同款约束)。
 *   2. **没配单价**时显示"未配置单价", 不显示 ¥0.00 ——
 *      "没配价"与"真没花钱"在数据上完全一样, 显示 ¥0 是在撒谎。
 *   3. 成本是**估算**: token 用量本身可能是估算值, 单价也可能随时调整。
 *      面板标题里必须带"估算"二字, 让读的人知道这是量级而不是账单。
 *
 * ⚠️ 单价不在前端算: 单价是后端 config 里的产品策略, 前端自己算就成了
 *   两份真相源 (改了后端单价大盘还显示旧价, 且没有任何报错)。
 */

import { useCallback, useEffect, useState } from 'react'
import { Card, Col, Empty, Row, Skeleton, Table, Tooltip } from 'antd'
import { InfoCircleOutlined } from '@ant-design/icons'
import SemanticTag from './SemanticTag'
// ⭐ 批次 8-T: 「取不到」与「零」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import {
  getLlmCostBreakdown,
  getTracesSummary,
  type LlmCostBreakdown,
  type LlmCostRow,
  type TracesSummary,
} from '../api/traces'

// ============================================================
// 纯函数格式化 (导出以便单测直接验证口径)
// ============================================================

/** token 数: 1234 → "1.2k" */
export function formatTokens(n: number): string {
  const v = Number(n) || 0
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}k`
  return String(v)
}

/** 耗时: 350 → "350ms"; 1500 → "1.5s" */
export function formatDuration(ms: number): string {
  const v = Number(ms) || 0
  if (v >= 1000) return `${(v / 1000).toFixed(1)}s`
  return `${Math.round(v)}ms`
}

/**
 * ⭐ 成本显示 —— 没配单价时返回"未配置单价"而不是 ¥0.00。
 *
 * 为什么: 单价为 0 有两种完全不同的含义 —— "这次调用免费" 与
 * "我们还没配价"。大盘把它显示成 ¥0.00, 读的人会以为"不花钱",
 * 于是**永远不会去配价**。这是个会自己藏起来的洞。
 */
export function formatCost(
  value: number,
  currency: string,
  priced: boolean,
): string {
  if (!priced) return '未配置单价'
  const v = Number(value) || 0
  const symbol = currency === 'CNY' ? '¥' : currency === 'USD' ? '$' : `${currency} `
  if (v === 0) return `${symbol}0.00`
  // ⚠️ 阈值取 1 而不是 0.01: 一次问答的 LLM 成本通常在**几分钱**量级,
  //   用两位小数会把它显示成 ¥0.01 —— 相对误差 20%+, 而这恰恰是
  //   最常被看的量级。
  if (v < 1) return `${symbol}${v.toFixed(4)}`
  return `${symbol}${v.toFixed(2)}`
}

// ============================================================
// 组件
// ============================================================

export default function LlmCostPanel() {
  const [summary, setSummary] = useState<TracesSummary | null>(null)
  const [breakdown, setBreakdown] = useState<LlmCostBreakdown | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setFailed(false)
    try {
      const [s, b] = await Promise.all([getTracesSummary(), getLlmCostBreakdown(30)])
      setSummary(s)
      setBreakdown(b)
    } catch {
      // ⚠️ 成本面板挂掉**不许**把整个大盘带崩 —— 它是附加信息。
      //   这里只标记"没数据", 大盘其余部分照常显示。
      setFailed(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  if (loading && !summary) {
    return (
      <Card title="LLM 成本账目">
        <Skeleton active paragraph={{ rows: 3 }} />
      </Card>
    )
  }

  if (failed && !summary) {
    return (
      <Card title="LLM 成本账目">
        <Empty
          description="成本数据不可用 (trace 未采集或接口异常)"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
        />
      </Card>
    )
  }

  if (!summary || !breakdown) return null

  const hasEstimate = summary.llm_calls_estimated > 0
  const priced = summary.cost?.priced ?? false
  const totalTokens = (summary.tokens_in || 0) + (summary.tokens_out || 0)
  // ⭐⭐ 批次 8-T: 账本读不出来时后端返回全 0 ——
  //   「0 次调用 / ¥0.00」与「读不出来」在数据上完全一样, 而这个面板的
  //   **全部用途**就是控成本 ⇒ 故障期的"我们没花钱"假象是最贵的那个。
  //   ⇒ 降级时所有数字显示 "—", 并把"暂无 LLM 调用记录"换成降级说明。
  const costPhase = fetchPhase({
    degraded: summary.degraded === true || breakdown.degraded === true,
  })
  const costDegraded = costPhase === 'degraded'

  const columns = [
    {
      title: '节点',
      dataIndex: 'name',
      key: 'name',
      render: (name: string) => (
        <span className="cost-text cost-text--c-primary-ff-font-mono">
          {name}
        </span>
      ),
    },
    {
      title: '调用',
      dataIndex: 'calls',
      key: 'calls',
      align: 'right' as const,
      render: (calls: number, row: LlmCostRow) => (
        <span className="cost-text-v cost-text-v--c-primary">
          {calls}
          {row.calls_estimated > 0 ? (
            <Tooltip title="其中含本地估算的 token 用量">
              <SemanticTag tone="var(--warning)" style={{ marginLeft: 6 }}>
                估算 {row.calls_estimated}
              </SemanticTag>
            </Tooltip>
          ) : null}
        </span>
      ),
    },
    {
      title: 'token',
      key: 'tokens',
      align: 'right' as const,
      render: (_: unknown, row: LlmCostRow) => (
        <span className="cost-text-c cost-text-c--c-secondary-font-variant-numeric-tabular-nums">
          {formatTokens(row.tokens_in)} / {formatTokens(row.tokens_out)}
        </span>
      ),
    },
    {
      title: '耗时',
      dataIndex: 'duration_ms',
      key: 'duration_ms',
      align: 'right' as const,
      render: (ms: number) => (
        <span className="cost-text-c cost-text-c--c-secondary-font-variant-numeric-tabular-nums">
          {formatDuration(ms)}
        </span>
      ),
    },
    {
      title: '估算成本',
      dataIndex: 'estimated_cost',
      key: 'estimated_cost',
      align: 'right' as const,
      render: (cost: number) => (
        <span className="cost-text-font-variant-numeric cost-text-font-variant-numeric--c-primary-font-variant-numeric-tabular-nums">
          {formatCost(cost, summary.cost?.currency ?? 'CNY', priced)}
        </span>
      ),
    },
  ]

  return (
    <Card
      title={
        <span>
          LLM 成本账目
          <Tooltip title="成本 = token 用量 × 单价, 两者都可能是估算值, 看的是量级不是账单">
            <InfoCircleOutlined
              style={{ marginLeft: 8, color: 'var(--text-tertiary)', fontSize: 13 }}
            />
          </Tooltip>
        </span>
      }
      extra={
        <span style={styles.cardExtra}>
          {/* ⭐ 窗口读后端 (2026-10-30 批次 8-L): trace 保留期默认 7 天,
              写死「近 30 天」是不实的。summary 与 breakdown 用**同一个**
              window_days ⇒ 同屏两个 N 不会打架。 */}
          近 {summary.window_days} 天 · {costDegraded ? '—' : summary.runs} 次运行
        </span>
      }
    >
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={12} sm={6}>
          <div style={styles.metricLabel}>LLM 调用</div>
          <div style={styles.metricValue}>
            {costDegraded ? '—' : summary.llm_calls}
            {hasEstimate ? (
              <SemanticTag tone="var(--warning)" style={{ marginLeft: 8 }}>
                含估算
              </SemanticTag>
            ) : null}
          </div>
        </Col>
        <Col xs={12} sm={6}>
          <div style={styles.metricLabel}>token 用量</div>
          <div style={styles.metricValue}>{costDegraded ? '—' : formatTokens(totalTokens)}</div>
        </Col>
        <Col xs={12} sm={6}>
          <div style={styles.metricLabel}>平均 LLM 耗时</div>
          <div style={styles.metricValue}>
            {costDegraded ? '—' : formatDuration(summary.avg_llm_ms)}
          </div>
        </Col>
        <Col xs={12} sm={6}>
          <div style={styles.metricLabel}>估算成本</div>
          <div style={styles.metricValue}>
            {costDegraded
              ? '—'
              : formatCost(
                summary.cost?.estimated_total ?? 0,
                summary.cost?.currency ?? 'CNY',
                priced,
              )}
          </div>
        </Col>
      </Row>

      {costDegraded ? (
        <FetchNotice phase="degraded" compact />
      ) : breakdown.rows.length === 0 ? (
        <Empty description="暂无 LLM 调用记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <Table
          size="small"
          pagination={false}
          rowKey="name"
          dataSource={breakdown.rows}
          // ⭐ 批次 8-T: 必须显式接管空态 (外层已判空/判降级, 这里兜底防漏)。
          locale={{ emptyText: '暂无 LLM 调用记录' }}
          columns={columns}
        />
      )}

      {!priced ? (
        <div style={styles.note}>
          未配置模型单价 (LLM_INPUT_PRICE_PER_MILLION / LLM_OUTPUT_PRICE_PER_MILLION),
          因此只显示调用与 token 量 —— 配置后这里会出现金额。
        </div>
      ) : null}
    </Card>
  )
}

// ============================================================
// 样式 (CSS 变量优先)
// ============================================================
const styles: Record<string, React.CSSProperties> = {
  cardExtra: {
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
  },
  metricLabel: {
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
    marginBottom: 4,
  },
  metricValue: {
    fontSize: 'var(--text-stat)',
    fontWeight: 600,
    color: 'var(--text-primary)',
    fontVariantNumeric: 'tabular-nums',
    display: 'flex',
    alignItems: 'center',
  },
  note: {
    marginTop: 12,
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
    lineHeight: 1.6,
  },
}
