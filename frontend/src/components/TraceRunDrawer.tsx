/**
 * TraceRunDrawer.tsx — 「查看本次 trace」(2026-10-22, B-6)
 *
 * 作用: 把后端 agent_traces 里**这一轮对话**的 span 明细摊开给人看:
 *   哪些节点跑了、各自耗时多少、LLM 调用花了多少 token、有没有报错。
 *
 * ⭐ 为什么此前做不到:
 *   库里明明按 run_id 存着每一行的 span, /api/traces/{run_id} 端点也早就有,
 *   但**后端从不下发 run_id** (done 事件里没有), 前端拿不到 → 端点零消费者。
 *   这不是"功能没做", 是**链路断在中间** —— 断的那一端修好之前,
 *   补再多前端代码也查不到东西。
 *   (B-6 修的是后端那一端: done 事件带 run_id。)
 *
 * ⚠️ 这里**刻意不做**的事:
 *   · 不改 TraceRail 去读库 —— 流式阶段库里还没有本轮的 span, 读出来是空的;
 *     TraceRail 继续管"正在发生什么", 本抽屉管"已经发生了什么"。
 *   · 不做任何聚合/推断 —— 数字全部来自后端, 前端不重算。
 *     前端再算一遍就是两份真相源(与 tokens 口径那条教训同族)。
 */

import { useCallback, useEffect, useState } from 'react'
import { Drawer, Table, Tag, Empty, Spin } from 'antd'
import { getTraceRun, type TraceSpan } from '../api/traces'
import { degradationSummary, degradationText } from '../degradations'

interface TraceRunDrawerProps {
  /** 本轮 run_id; 空串 = 本轮没有 trace, 不该打开 */
  runId: string
  open: boolean
  onClose: () => void
}

const KIND_LABEL: Record<string, string> = {
  node: '节点',
  llm: 'LLM',
  tool: '工具',
}

export default function TraceRunDrawer({ runId, open, onClose }: TraceRunDrawerProps) {
  const [spans, setSpans] = useState<TraceSpan[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!runId) return
    setLoading(true)
    setError(null)
    try {
      const detail = await getTraceRun(runId)
      setSpans(detail.spans || [])
    } catch (e: any) {
      // ⚠️ 查不到 trace 不该把对话页搞崩 —— 它是**排障辅助**, 不是主链路。
      setError(e?.message || '加载 trace 失败')
    } finally {
      setLoading(false)
    }
  }, [runId])

  useEffect(() => {
    if (open) {
      load()
    } else {
      // 关闭时清空: 下一轮打开时看到的是**那一轮**的 span, 不是上一轮的残留
      setSpans([])
      setError(null)
    }
  }, [open, load])

  // 引用质量 (B-5): 引用校验发生在 safety 节点, 计数落在那一行的 span meta 里
  const citationRow = spans.find(
    (s) => s.kind === 'node' && typeof s.meta?.citation_cited === 'number'
  )

  // ⭐ 降级摘要 (2026-10-23, 批次 7-M · 补 P7 的最后一环):
  //   后端把降级写进 span meta(tracer._degradation_meta), 但此前**没有任何
  //   前端消费者** ⇒ 降级只到 API 层 ⇒ "可计算"不是"看得见"。
  //   典型症状: 工具循环降级后, 用户的答案"看起来完全正常", 而这一轮一个
  //   工具都没调 —— 没有这一栏就**没有任何证据**支持"它没调"。
  //
  //   ⚠️ 不做前端聚合: 每条降级**各自**一行, 条数用后端给的 count ——
  //     前端再求一次和就是第二个真相源。
  const degradationRows = spans
    .map((s) => ({ span: s, summary: degradationSummary(s.meta) }))
    .filter(
      (x): x is { span: TraceSpan; summary: NonNullable<typeof x.summary> } =>
        x.summary !== null,
    )

  return (
    <Drawer
      title={
        <span style={{ fontSize: 'var(--text-sm)', fontWeight: 600 }}>
          本次运行 trace
          {runId ? (
            <span
              style={{
                marginLeft: 8,
                fontFamily: 'var(--font-mono)',
                fontSize: 'var(--text-xs)',
                color: 'var(--text-tertiary)',
              }}
            >
              {runId}
            </span>
          ) : null}
        </span>
      }
      width={720}
      open={open}
      onClose={onClose}
      destroyOnClose
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: 32 }}>
          <Spin />
        </div>
      ) : error ? (
        <Empty description={error} />
      ) : spans.length === 0 ? (
        <Empty description="本轮没有可显示的 span" />
      ) : (
        <>
          {degradationRows.length > 0 ? (
            <div
              data-testid="trace-degradation"
              style={{
                marginBottom: 12,
                padding: '8px 12px',
                borderRadius: 6,
                // ⚠️ 凹陷面用 --bg-hover, **不是** --bg-subtle ——
                //   浅色主题下 --bg-subtle 就是白(#FFFFFF), 而抽屉底也是白
                //   ⇒ 白卡涂白 = 隐形 (tokens.css 纪律 2)。
                background: 'var(--bg-hover)',
                border: '1px solid var(--border-default)',
                fontSize: 'var(--text-xs)',
                color: 'var(--text-secondary)',
              }}
            >
              {degradationRows.map(({ span, summary }) => (
                <div key={`${span.kind}-${span.name}-deg`} style={{ marginBottom: 2 }}>
                  <span style={{ color: 'var(--warning)', marginRight: 6 }}>⚠</span>
                  <span style={{ fontFamily: 'var(--font-mono)' }}>{span.name}</span>
                  <span style={{ marginLeft: 6 }}>
                    降级 {summary.count} 项 · {degradationText(summary)}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
          {citationRow ? (
            <div
              style={{
                marginBottom: 12,
                padding: '8px 12px',
                borderRadius: 6,
                // ⭐ 同上: --bg-subtle 在浅色下是白 ⇒ 涂在白抽屉底上等于没涂。
                background: 'var(--bg-hover)',
                border: '1px solid var(--border-default)',
                fontSize: 'var(--text-xs)',
                color: 'var(--text-secondary)',
              }}
            >
              引用校验: 合规 {citationRow.meta?.citation_cited ?? 0} 条 · 幻觉{' '}
              {citationRow.meta?.citation_unknown ?? 0} 条 · 可用证据{' '}
              {citationRow.meta?.citation_available ?? 0} 条
            </div>
          ) : null}
          <Table<TraceSpan>
            size="small"
            rowKey={(r, i) => `${r.kind}-${r.name}-${i}`}
            pagination={false}
            dataSource={spans}
            columns={[
              {
                title: '类型',
                dataIndex: 'kind',
                width: 72,
                render: (k: string) => <Tag>{KIND_LABEL[k] || k}</Tag>,
              },
              {
                title: '名称',
                dataIndex: 'name',
                ellipsis: true,
                render: (n: string) => (
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)' }}>
                    {n}
                  </span>
                ),
              },
              {
                title: '耗时',
                dataIndex: 'duration_ms',
                width: 88,
                align: 'right',
                render: (ms: number) => `${Math.round(ms || 0)} ms`,
              },
              {
                title: '状态',
                dataIndex: 'status',
                width: 72,
                render: (s: string) => (
                  <span
                    style={{
                      color: s === 'error' ? 'var(--danger)' : 'var(--text-secondary)',
                    }}
                  >
                    {s}
                  </span>
                ),
              },
            ]}
          />
        </>
      )}
      <div
        style={{
          marginTop: 12,
          fontSize: 'var(--text-xs)',
          color: 'var(--text-tertiary)',
        }}
      >
        ⭐ token 数不在这里显示: 精确值与估算值混在一起会误导
        (LLM span 的 token 口径由后端 token_source 字段区分, 见 AGENTS.md 可观测边界)。
      </div>
    </Drawer>
  )
}
