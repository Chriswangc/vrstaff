/**
 * degradations.ts — 降级(stage / reason)码表与读取助手
 *
 * ⭐ 为什么单独一个模块, 而不是塞进 TraceRunDrawer:
 *   码表是**数据**, 组件是**呈现** —— 码表要能被守卫直接断言
 *   (不许"看着像对就行"), 所以它得是一个不依赖 React/antd 的纯模块。
 *
 * ⭐ 后端契约 (backend/app/observability/tracer.py::_degradation_meta):
 *   {
 *     degradation_entries: [{stage, reason}]   ← **配对**记录, 新形态
 *     degradation_stages:  [string]             ← 扁平数组(聚合用)
 *     degradation_reasons: [string]             ← 扁平数组(聚合用)
 *     degradation_count:   number
 *   }
 *
 *   ⚠️ **前端不许把两个扁平数组按下标配对** ——
 *     它们在旧形态里是各自独立产出的, 长度可能不同 ⇒ 按下标配对就是
 *     **张冠李戴**(把"检索降级"报成"派单降级")。
 *     ⇒ 只有 `degradation_entries` 是可信的配对来源;
 *       旧行(库里已存的)没有它 ⇒ 退化成"分两栏列", **绝不硬配**。
 *
 * ⚠️ 未知码**原样显示**: 前端不许猜 ——
 *   猜错等于编了一个不存在的降级原因, 比显示原始码更糟。
 */

/** 一条降级记录(阶段 + 原因) */
export interface DegradationEntry {
  stage: string
  reason: string
}

/** 一轮里某个 span 的降级摘要 */
export interface DegradationSummary {
  /** 降级条数 —— **后端给的**, 前端不自己数 */
  count: number
  /** 配对记录; null = 这一行**不能**安全配对(旧行 / 长度不等) */
  entries: DegradationEntry[] | null
  /** 阶段列表(原样码) */
  stages: string[]
  /** 原因列表(原样码) */
  reasons: string[]
  /** entries 是否可信 */
  paired: boolean
}

/**
 * 阶段码 → 中文标签
 *
 * ⚠️ 这份码表必须与后端实际写出的 stage 对齐
 *   (backend/app/agents/{employees,supervisor,safety,fusion}.py)
 *   ⇒ 漏一个就显示原始码(不崩, 但不好看) —— 宁可漏, 不可编。
 */
export const DEGRADATION_STAGE_LABELS: Record<string, string> = {
  tool_loop: '工具循环',
  supervisor: '派单',
  fusion: '答案融合',
  retrieval: '检索',
  citation: '引用校验',
  safety: '安全层',
  guardrail: '判定护栏',
}

/** 原因码 → 中文标签(同款纪律: 漏 ⇒ 显示原始码, 不编) */
export const DEGRADATION_REASON_LABELS: Record<string, string> = {
  bind_tools_failed: '工具绑定失败',
  llm_unavailable: '模型不可用',
  deep_agent_factory_failed: '深度代理创建失败',
  deep_agent_invoke_failed: '深度代理调用失败',
  deep_agent_budget_exceeded: '深度代理预算超限（已降级为单趟作答）',
  injection_blocked: '检测到提示注入，已拦截并改走静态派单',
  employee_tool_loop_max_steps: '工具步数用满',
  employee_tool_loop_round_timeout: '单轮工具超时',
  employee_tool_loop_total_timeout: '整轮工具超时',
  agents_exhausted: '候选代理用尽',
  llm_failed: '派单模型调用失败',
  malformed_response: '派单返回无法解析',
  merge_llm_failed: '答案结构化拼接降级',
  empty_upstream_answer: '上游没有产出答案',
  guardrail_unavailable: '判定护栏不可用',
  path_failed: '检索通路失败',
  permission_exempt: '权限豁免通路',
  no_evidence: '没有可用证据',
  unknown_citation: '引用无法对应证据',
}

/** 阶段码 → 标签(未知码原样返回) */
export function degradationStageLabel(code: string): string {
  return DEGRADATION_STAGE_LABELS[code] || code
}

/** 原因码 → 标签(未知码原样返回) */
export function degradationReasonLabel(code: string): string {
  return DEGRADATION_REASON_LABELS[code] || code
}

function toStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((v): v is string => typeof v === 'string' && v.length > 0)
}

/**
 * 从 span meta 里读出降级摘要。
 *
 * @returns 没有降级时返回 null —— "没有"与"降级数为 0"是两回事,
 *   前端必须显示成"没有这一栏", 而不是显示"0 次降级"(那是在说"查过了没有")。
 */
export function degradationSummary(
  meta: Record<string, any> | null | undefined,
): DegradationSummary | null {
  if (!meta || typeof meta !== 'object') return null

  const rawCount = (meta as any).degradation_count
  const count = typeof rawCount === 'number' ? rawCount : null
  const stages = toStringArray((meta as any).degradation_stages)
  const reasons = toStringArray((meta as any).degradation_reasons)

  // ---- 新形态: 配对记录 ----
  if (Array.isArray((meta as any).degradation_entries)) {
    const entries: DegradationEntry[] = (meta as any).degradation_entries
      .filter((e: any) => e && typeof e === 'object')
      .map((e: any) => ({ stage: String(e.stage ?? ''), reason: String(e.reason ?? '') }))
      .filter((e: DegradationEntry) => e.stage || e.reason)
    if (entries.length === 0) {
      // 有 count 但一条也读不出来 ⇒ 数据有问题, 不显示"0 次降级"
      return count !== null && count > 0
        ? { count, entries: null, stages, reasons, paired: false }
        : null
    }
    return { count: count ?? entries.length, entries, stages, reasons, paired: true }
  }

  // ---- 旧形态: 只有两个扁平数组 ----
  if (stages.length === 0 && reasons.length === 0) {
    return count !== null && count > 0
      ? { count, entries: null, stages, reasons, paired: false }
      : null
  }
  // ⚠️ 长度相等**才敢**配对; 不等 ⇒ 宁可不配(宁可两栏列, 不可张冠李戴)
  const canPair = stages.length > 0 && stages.length === reasons.length
  return {
    count: count ?? Math.max(stages.length, reasons.length),
    entries: canPair ? stages.map((s, i) => ({ stage: s, reason: reasons[i] })) : null,
    stages,
    reasons,
    paired: canPair,
  }
}

/**
 * 降级摘要 → 人读的一句话。
 *
 * ⭐ 配对时给"阶段 · 原因"; 配不了就分两栏列 —— **绝不硬配**。
 */
export function degradationText(summary: DegradationSummary): string {
  if (summary.entries) {
    return summary.entries
      .map((e) => {
        const stage = e.stage ? degradationStageLabel(e.stage) : '未标注阶段'
        const reason = e.reason ? degradationReasonLabel(e.reason) : '未标注原因'
        return `${stage} · ${reason}`
      })
      .join('；')
  }
  const parts: string[] = []
  if (summary.stages.length) {
    parts.push(`阶段 ${summary.stages.map(degradationStageLabel).join(' / ')}`)
  }
  if (summary.reasons.length) {
    parts.push(`原因 ${summary.reasons.map(degradationReasonLabel).join(' / ')}`)
  }
  // ⚠️ 有条数却读不出任何明细 ⇒ 这是**数据有问题**, 不是"没有降级"
  //   ⇒ 如实说"明细缺失", 绝不显示成"0 项"(那是在替后端编结论)。
  if (!parts.length) return '明细缺失'
  return parts.join('；')
}
