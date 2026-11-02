/**
 * CitationQualityPanel.tsx — 大盘的引用质量面板 (2026-10-22, B-5)
 *
 * 回答一个问题: **答案里标出来的 [n], 有多少是真的指向了证据**。
 *
 * ⭐ 为什么这个指标值得单独一行:
 *   引用编号是"答案里哪句话来自哪段资料"的唯一凭据 (app/agents/citation.py)。
 *   编号指错了 = 有一句话看着有来源, 实际没有 —— 在界面上它和真有来源的
 *   一句话**长得一模一样**。这是最难被发现的一类内容缺陷。
 *
 * ⚠️ 三条"不许撒谎"的纪律 (与后端口径一一对应):
 *   1. **没数据时显示 "—", 不显示 0%** ——
 *      "没测过"与"测过且没有幻觉"在数据上完全一样, 显示 0% 是在替后端
 *      下一个它没有依据的结论 (后端 aggregate_traces 分母为 0 时返回 None,
 *      就是为了守住这一条)。
 *   2. **比率不在前端算** —— 后端已经按"合规引用 / (合规+幻觉)"算好了,
 *      前端再乘一遍 100 就成了两份真相源。
 *   3. **分项计数必须一起显示** —— 单看一个百分比不知道分母多大,
 *      "100% 合规"可能只基于 1 条引用。
 */

import { useCallback, useEffect, useState } from 'react'
import { Card, Col, Empty, Row, Skeleton, Tooltip } from 'antd'
import { InfoCircleOutlined } from '@ant-design/icons'
import SemanticTag from './SemanticTag'
import { getTracesSummary, type TracesSummary } from '../api/traces'

// ============================================================
// 纯函数格式化 (导出以便单测直接验证口径)
// ============================================================

/**
 * ⭐ 比率显示 —— null/undefined/NaN 一律显示 "—" 而不是 0%。
 *
 * 为什么: 0% 是在断言"没有幻觉", 而 "—" 说的是"没测过"。
 * 把两者混同会让大盘给出一个它没有依据的安心信号。
 */
export function formatRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined) return '—'
  const v = Number(rate)
  if (!Number.isFinite(v)) return '—'
  return `${(v * 100).toFixed(1)}%`
}

/**
 * 幻觉引用率的语义色 —— 有幻觉才标红, 没数据不标。
 *
 * ⚠️ 不按阈值分档: 这不是"打分", 是"有没有"。10% 与 30% 都是有幻觉,
 * 涂成同一个红即可; 引入阈值会制造一个"安全线"的错觉。
 */
export function hallucinationTone(rate: number | null | undefined): string {
  if (rate === null || rate === undefined) return 'var(--text-tertiary)'
  const v = Number(rate)
  if (!Number.isFinite(v)) return 'var(--text-tertiary)'
  return v > 0 ? 'var(--danger)' : 'var(--success)'
}

export default function CitationQualityPanel() {
  const [summary, setSummary] = useState<TracesSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setFailed(false)
    try {
      setSummary(await getTracesSummary())
    } catch {
      // ⚠️ 引用质量面板挂掉**不许**把整个大盘带崩 —— 它是附加信息。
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
      <Card title="引用质量">
        <Skeleton active paragraph={{ rows: 1 }} />
      </Card>
    )
  }

  if (failed && !summary) {
    return (
      <Card title="引用质量">
        <Empty
          description="引用数据不可用 (trace 未采集或接口异常)"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
        />
      </Card>
    )
  }

  if (!summary) return null

  const compliance = summary.citation_compliance_rate
  const hallucination = summary.hallucination_citation_rate
  const total = summary.citation_total ?? 0

  return (
    <Card
      title={
        <span>
          引用质量
          <Tooltip title="答案里的 [n] 有多少真的指向了证据；分母 = 答案总共引用了多少条">
            <InfoCircleOutlined
              style={{ marginLeft: 8, color: 'var(--text-tertiary)', fontSize: 13 }}
            />
          </Tooltip>
        </span>
      }
      extra={
        <span style={styles.cardExtra}>
          {/* ⭐ 窗口读后端 (2026-10-30 批次 8-L): trace 保留期默认 7 天,
              写死「近 30 天」是不实的(后 23 天恒为空)。 */}
          近 {summary.window_days} 天 · {summary.runs} 次运行
        </span>
      }
    >
      <Row gutter={[16, 16]}>
        <Col xs={12} sm={8}>
          <div style={styles.metricLabel}>引用合规率</div>
          <div style={styles.metricValue}>
            {formatRate(compliance)}
            {total > 0 ? (
              <span style={styles.metricSub}>
                合规 {summary.citation_cited ?? 0} / 共 {total}
              </span>
            ) : null}
          </div>
        </Col>
        <Col xs={12} sm={8}>
          <div style={styles.metricLabel}>幻觉引用率</div>
          <div style={styles.metricValue}>
            <SemanticTag tone={hallucinationTone(hallucination)}>
              {formatRate(hallucination)}
            </SemanticTag>
            {total > 0 ? (
              <span style={styles.metricSub}>幻觉 {summary.citation_unknown ?? 0} 条</span>
            ) : null}
          </div>
        </Col>
        <Col xs={24} sm={8}>
          <div style={styles.metricLabel}>引用总数</div>
          <div style={styles.metricValue}>{total}</div>
        </Col>
      </Row>

      {total === 0 ? (
        <div style={styles.note}>
          近 {summary.window_days} 天没有记录到引用 —— 显示 "—" 而不是 0%: 没测过与"测过且没有幻觉"
          是两回事, 前端不替后端下结论。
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
    gap: 8,
  },
  metricSub: {
    fontSize: 'var(--text-xs)',
    fontWeight: 400,
    color: 'var(--text-tertiary)',
  },
  note: {
    marginTop: 12,
    fontSize: 'var(--text-xs)',
    color: 'var(--text-tertiary)',
    lineHeight: 1.6,
  },
}
