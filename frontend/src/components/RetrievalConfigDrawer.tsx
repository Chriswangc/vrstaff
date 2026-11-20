/**
 * ============================================================
 * RetrievalConfigDrawer.tsx — 全局配置抽屉 (演示档)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑。
 *
 * ⭐ 这里收拢了三块**演示档**配置, 原来散在两个地方:
 *   · OverviewPage 的「全局控制面板」(模型服务商 / 检索策略开关 / 全局权限)
 *   · ChatRetrievalPage 右侧常驻的「检索配置面板」(五路权重 / 权限过滤 / 重排)
 *   ⇒ 前者是**检索 concern**却长在员工总览页上; 后者是 264px 的**第三栏**,
 *     正是"三栏挤在一起"的元凶。两者合并进同一个抽屉, 按需推出。
 *
 * ⭐ 演示纪律: 无后端端点的配置项一律挂 DemoBadge ——
 *   "演示被当真"比"没有这个面板"更糟。
 */

import { useState } from 'react'
import { Select, Slider, Switch } from 'antd'
import DemoBadge from './DemoBadge'
import SemanticTag from './SemanticTag'
import { useAuthStore, roleLabel } from '../stores/auth'
import { cssVars } from '../theme/cssVars'

/** 模型服务商候选 (演示档: 后端无切换端点) */
const MODEL_PROVIDERS = [
  { value: 'zhipu-glm', label: '智谱 GLM-4 (主)' },
  { value: 'openai-compat', label: 'OpenAI 兼容端点' },
  { value: 'local-vllm', label: '本地 vLLM (离线)' },
]

/** 五路检索来源 (与后端五路混合检索一一对应) */
const WEIGHT_ROUTES = [
  { key: 'vector', label: '向量 Milvus', tone: 'var(--accent-cyan)' },
  { key: 'bm25', label: 'BM25 关键词', tone: 'var(--warning)' },
  { key: 'graph', label: '知识图谱', tone: 'var(--success)' },
  { key: 'weknora', label: 'WeKnora', tone: 'var(--agent-accent)' },
  { key: 'mcp', label: 'MCP 扩展源', tone: 'var(--agent-accent)' },
] as const

export default function RetrievalConfigDrawer() {
  const user = useAuthStore((s) => s.user)

  // 演示档状态 (纯前端, 不发请求 —— DemoBadge 声明这一点)
  const [provider, setProvider] = useState('zhipu-glm')
  const [weights, setWeights] = useState<Record<string, number>>({
    vector: 40,
    bm25: 25,
    graph: 15,
    weknora: 10,
    mcp: 10,
  })
  const [permFilter, setPermFilter] = useState(true)
  const [rerank, setRerank] = useState(true)

  return (
    <div className="rcfg-col rcfg-col--d-flex-fd-col-g-space-5" data-testid="retrieval-config">
      {/* ---------- 模型服务商 ---------- */}
      <section>
        <SectionLabel label="模型服务商" badge />
        <Select
          size="small"
          value={provider}
          onChange={setProvider}
          options={MODEL_PROVIDERS}
          className="fe-control-full"
          data-testid="overview-provider-select"
        />
      </section>

      {/* ---------- 五路检索权重 (RRF 融合) ---------- */}
      <section>
        <SectionLabel label="五路检索权重 (RRF 融合)" badge />
        {WEIGHT_ROUTES.map((r) => (
          <div key={r.key} className="rcfg-box rcfg-box--mb-4">
            <div
              className="rcfg-row rcfg-row--d-flex-jc-between-fs-xs-c-secondary"
            >
              <span className="rcfg-row-d rcfg-row-d--d-inline-flex-ai-center-g-6">
                <span className="rcfg-box-w rcfg-box-w--w-8-h-8-br-2-fs2-0 fe-bg" style={cssVars({ '--fe-bg': r.tone })} />
                {r.label}
              </span>
              <span className="stat-number stat-number--fs-xs" >
                {weights[r.key]}%
              </span>
            </div>
            <Slider
              value={weights[r.key]}
              onChange={(v) => setWeights((w) => ({ ...w, [r.key]: v }))}
              tooltip={{ open: false }}
              className="fe-slider-tight"
              data-testid={`retrieval-weight-${r.key}`}
            />
          </div>
        ))}
      </section>

      {/* ---------- 权限 ---------- */}
      <section className="rcfg-box-bdt rcfg-box-bdt--bdt-1px-solid-var-border-subtle-pt-10">
        <SectionLabel label="权限" badge />
        <div className="rcfg-block rcfg-block--d-flex-ai-center-g-4-fw2-wrap-mb-8">
          {/* ⭐ 8-O: 显示**显示名**, 不是 role_<hex12>。
              自定义角色在 user.roles 里是 id, 直接渲染就是把内部标识摊给读者
              (与 8-N 修掉的"审批发起人显示裸 id"同族)。 */}
          {(user?.roles ?? []).map((r) => (
            <SemanticTag key={r} tone="var(--brand-text)">
              {roleLabel(user, r)}
            </SemanticTag>
          ))}
          {(!user?.roles || user.roles.length === 0) && (
            <span className="rcfg-text rcfg-text--fs-xs-c-muted">未声明角色</span>
          )}
        </div>
        <SwitchRow label="检索层权限过滤" checked={permFilter} onChange={setPermFilter} testId="overview-perm-switch" />
        <SwitchRow label="重排 Reranker" checked={rerank} onChange={setRerank} testId="overview-rerank-switch" />
      </section>

      <div className="rcfg-text-lh rcfg-text-lh--fs-xs-c-muted-lh-1d6">
        权重与开关当前为前端演示状态；检索由后端五路混合 + RRF 融合统一执行。
      </div>
    </div>
  )
}

function SectionLabel({ label, badge }: { label: string; badge?: boolean }) {
  return (
    <div
      className="rcfg-block-d rcfg-block-d--d-inline-flex-ai-center-g-6-fs-xs-c-secondary-fw-5vc9ut"
    >
      {label}
      {badge && <DemoBadge />}
    </div>
  )
}

function SwitchRow({
  label,
  checked,
  onChange,
  testId,
}: {
  label: string
  checked: boolean
  onChange: (v: boolean) => void
  testId: string
}) {
  return (
    <span
      className="rcfg-block-d-2 rcfg-block-d-2--d-inline-flex-ai-center-g-6-fs-sm-c-secondary-mr-12"
    >
      <Switch size="small" checked={checked} onChange={onChange} data-testid={testId} />
      {label}
    </span>
  )
}
