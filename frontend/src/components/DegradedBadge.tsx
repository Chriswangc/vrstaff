/**
 * ============================================================
 * DegradedBadge.tsx — 任务卡上的「有降级」标记 (2026-12-04 P1 批次)
 * ============================================================
 *
 * ⭐⭐ 为什么要它 (背景: 状态说成功、答案说没干完):
 *
 *   C2 给普通员工路径补墙钟预算后, 步数用满从「抛异常 ⇒ 任务 FAILED ⇒
 *   用户只见『服务暂时不可用』」改成「单趟作答 + 降级记录 + 答案正文前置说明」。
 *   于是同一件事在界面上的两句话互相矛盾:
 *     · 任务卡状态列: DONE
 *     · 答案正文:     「工具调用未完成」
 *   降级明细此前**只经 trace span 暴露**(observability/tracer.py),
 *   任务列表页拿不到 ⇒ 用户**无从知道**这次任务是打折完成的。
 *
 *   本组件是那个"用户知道"的地方: 任务卡上多一个「有降级」标记。
 *   PRD: dev-team/prd-vrstaff-degraded-task-status-2026-12-04.md
 *
 * ⭐⭐ 为什么判定逻辑**只在这里**:
 *   同一批任务在两个地方看(任务台表 / 员工工作台任务表)。判定散在两处
 *   就会变成"同一份数据两个口径"(批次 8-N 的纪律)。⇒ 解析 + 判定 + 渲染
 *   都在本文件, 两个列表都调它。
 *
 * ⭐⭐ 为什么**只标 DONE**:
 *   降级与失败可以同时发生(某个动作失败 + 检索降级)。状态是单值、降级是
 *   集合, 混在一起会丢信息。⇒ 降级做成**独立于状态标签的标记**,
 *   且只出现在"完成了但结果不完整"的任务上 —— FAILED/CANCELLED 的任务
 *   状态标签已经说了"没成", 再叠标记是噪音。
 */

import { Tooltip } from 'antd'
import SemanticTag from './SemanticTag'
import { DEGRADED_TONE } from '../theme/semantic'

/**
 * ⭐ 一条降级记录 —— 形状**直接取自后端降级侧车**
 *   (app/graph/state.py::degradations, app/agents/safety.py)
 *   ⇒ 前端不重塑形, 不另造字段名映射表(避免第二份真相)。
 *   未知字段原样保留。
 */
export interface TaskDegradation {
  stage?: string
  reason?: string
  [key: string]: unknown
}

/** 列表里出现这个标记的判定: 只标 DONE */
export const DEGRADED_STATUS = 'DONE'

/** 标记文案(单一出处, 两个列表都取这里) */
export const DEGRADED_LABEL = '有降级'

/**
 * 从 `result_json` 解析降级明细。
 *
 * ⭐ 容错纪律: `result_json` 是后端写的 TEXT, 解析失败**不得**把页面带崩
 *   ⇒ 坏 JSON 一律回落成"没有降级"(而不是抛)。
 */
export function parseTaskDegradations(resultJson?: string | null): TaskDegradation[] {
  if (!resultJson) return []
  let parsed: unknown
  try {
    parsed = JSON.parse(resultJson)
  } catch {
    return []
  }
  if (!parsed || typeof parsed !== 'object') return []
  const list = (parsed as { degradations?: unknown }).degradations
  if (!Array.isArray(list)) return []
  return list.filter((d): d is TaskDegradation => !!d && typeof d === 'object')
}

/** 该任务是不是"完成了但有降级" */
export function isDegradedTask(task: {
  status?: string | null
  result_json?: string | null
}): boolean {
  if ((task.status ?? '') !== DEGRADED_STATUS) return false
  return parseTaskDegradations(task.result_json).length > 0
}

/**
 * 悬停说明: 说清"这次降级了什么", 而不是只丢一句"有降级"。
 *   (PRD US-1-e: 标记必须说得清降级了什么)
 */
export function degradationSummary(degradations: TaskDegradation[]): string {
  if (degradations.length === 0) return ''
  const lines = degradations.map((d, i) => {
    const stage = String(d.stage ?? '').trim() || '阶段未记录'
    const reason = String(d.reason ?? '').trim() || '原因未记录'
    return `${i + 1}. ${stage} · ${reason}`
  })
  return `本次任务完成但有降级（${degradations.length} 条）：\n${lines.join('\n')}`
}

interface Props {
  task: { status?: string | null; result_json?: string | null }
}

/**
 * 任务详情里的降级清单(阶段 + 原因)。
 *   - 没有降级时返回 null ⇒ **不留空壳标题**(PRD US-1-f)
 *   - 长文本截断(PRD 风险 R5): 降级原因可能是工具错误栈, 不能把面板撑爆
 */
export function DegradationList({
  task,
}: {
  task: { status?: string | null; result_json?: string | null }
}) {
  const degradations = parseTaskDegradations(task.result_json)
  if (degradations.length === 0) return null
  return (
    <div className="task-degradation-list" data-testid="task-degradation-list">
      <div className="task-degradation-list-title">降级明细（{degradations.length} 条）</div>
      <ul className="task-degradation-list-items">
        {degradations.map((d, i) => (
          <li key={`${String(d.stage ?? '')}-${i}`} className="task-degradation-item">
            <span className="task-degradation-stage">
              {String(d.stage ?? '').trim() || '阶段未记录'}
            </span>
            <span className="task-degradation-reason">
              {String(d.reason ?? '').trim() || '原因未记录'}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * 任务卡上的「有降级」标记。
 *   - 不满足条件时返回 null ⇒ **调用方不需要写 if**
 *   - `data-testid="task-degraded-badge"` ⇒ 测试与走查能精确定位
 */
export default function DegradedBadge({ task }: Props) {
  const degradations = parseTaskDegradations(task.result_json)
  if ((task.status ?? '') !== DEGRADED_STATUS || degradations.length === 0) return null
  return (
    <Tooltip title={degradationSummary(degradations)}>
      {/* ⭐ 用一层 span 承载 testid 与布局类, 不给 SemanticTag 加 prop ——
          SemanticTag 是全站共用组件, 为一个标记改它的接口会波及所有调用方。 */}
      <span className="task-degraded-badge" data-testid="task-degraded-badge">
        <SemanticTag tone={DEGRADED_TONE} title={degradationSummary(degradations)}>
          {DEGRADED_LABEL}
        </SemanticTag>
      </span>
    </Tooltip>
  )
}
