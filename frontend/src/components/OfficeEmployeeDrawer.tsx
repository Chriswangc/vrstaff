/**
 * ============================================================
 * OfficeEmployeeDrawer.tsx — 某位员工的工作状态详情(右侧抽屉)
 * ============================================================
 *
 * ⭐ 为什么是抽屉而不是"跳到员工工作台":
 *   抽屉让"一个人被细看"与"其他人还在动"**同时成立** —— 办公室画面留在
 *   左边, 用户能看着别人干活的同时读这个人的细节。直接跳工作台会换掉
 *   整个视图, 那个"看着办公室"的感觉就没了。
 *
 * ⭐ 抽屉负责"当前态 + 身份", 不负责"全部历史":
 *   完整的动作流水与状态流转时间线在员工工作台里(EmployeeWorkspace 的
 *   任务/账本两个 tab)。这里**不搬**它们过来 —— 搬过来就是第二份实现,
 *   两处 UI 会各自漂移。底部一个「进入工作台」按钮把用户带过去。
 *
 * ⭐ 降级纪律(沿用 EmployeesRoster.tsx):
 *   · capabilities 空 → "未挂载外部系统", **不显示成错误态**
 *   · stats 为 null(取不到) → **不渲染统计行**, 不显示 0
 *   · 详情取不到 → 显式错误 + 重试, **不显示空列表**
 *     (空列表会被读成"这个人没动作")
 */

import { Drawer, Button, Empty, Spin, Descriptions, Space, Tooltip } from 'antd'
import { RightOutlined } from '@ant-design/icons'
import { EmployeeAvatar } from './EmployeeAvatar'
import { SemanticTag } from './SemanticTag'
import { WORK_STATE_LABELS, STATUS_LABELS, RISK_LABELS } from '../stores/workforce'
import { workStateTone, statusTone, riskTone } from '../theme/semantic'
import { useNavigationStore } from '../stores/navigation'
import type { OfficeEmployeeDetail } from '../api/office'

interface OfficeEmployeeDrawerProps {
  detail: OfficeEmployeeDetail | null
  loading: boolean
  error: string | null
  /** employee_id → display_name, 用于把转交目标 id 解析成名字 */
  nameOf: (id: string) => string
  onClose: () => void
  onRetry: () => void
}

export default function OfficeEmployeeDrawer({
  detail,
  loading,
  error,
  nameOf,
  onClose,
  onRetry,
}: OfficeEmployeeDrawerProps) {
  const jumpToEmployee = useNavigationStore((s) => s.jumpToEmployee)

  const state = detail?.work_state ?? 'unknown'
  const isPending = state === 'awaiting_approval'
  const showPendingBadge = (detail?.waiting_approval_count ?? 0) > 0 && !isPending

  return (
    <Drawer
      open={!!detail || !!error || loading}
      onClose={onClose}
      /* ⭐ 响应式宽度: 窄屏上 480px 固定宽会把抽屉推出视口。
         min() 是 CSS 函数, antd Drawer 的 width 接受字符串并原样写进样式。 */
      width="min(480px, 100vw)"
      destroyOnHidden
      title={
        detail ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <EmployeeAvatar
              employeeId={detail.avatar || detail.employee_id}
              size={40}
              title={detail.display_name}
            />
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 600, fontSize: 'var(--text-base)' }}>
                {detail.display_name}
              </div>
              <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)' }}>
                {detail.title}
              </div>
            </div>
          </div>
        ) : (
          '员工详情'
        )
      }
      data-testid="office-drawer"
    >
      {loading && !detail && (
        <div style={{ display: 'flex', justifyContent: 'center', padding: '48px 0' }}>
          <Spin size="small" />
        </div>
      )}

      {/* ⭐ 详情取不到 → 显式错误 + 重试。绝不渲染成空列表。 */}
      {error && !loading && (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Empty
            style={{ padding: '32px 0' }}
            description={
              <span style={{ color: 'var(--text-secondary)' }}>
                取不到这位员工的详情
                <br />
                <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-xs)' }}>
                  {error}
                </span>
              </span>
            }
          />
          <Button block onClick={onRetry}>
            重试
          </Button>
        </Space>
      )}

      {detail && (
        <Space direction="vertical" size={20} style={{ width: '100%' }}>
          {/* ---------- 状态 ---------- */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 'var(--text-sm)', color: workStateTone(state) }}>
              {WORK_STATE_LABELS[state] ?? WORK_STATE_LABELS.unknown}
            </span>
            {showPendingBadge && (
              <SemanticTag tone="var(--warning)" title="有任务卡在审批闸上, 等人批准">
                等审批 {detail.waiting_approval_count}
              </SemanticTag>
            )}
            {detail.degraded && (
              <SemanticTag tone="var(--text-tertiary)" title="后端统计查询失败, 状态不可信">
                状态未知
              </SemanticTag>
            )}
          </div>

          {detail.description && (
            <div style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)' }}>
              {detail.description}
            </div>
          )}

          {/* ---------- 当前任务 ---------- */}
          <Section title="当前任务">
            {detail.current_task ? (
              <Descriptions
                size="small"
                column={1}
                colon={false}
                items={[
                  { key: 'title', label: '任务', children: detail.current_task.title },
                  {
                    key: 'goal',
                    label: '目标',
                    children: detail.current_task.goal || '—',
                  },
                  {
                    key: 'status',
                    label: '状态',
                    children: (
                      <span style={{ color: statusTone(detail.current_task.status) }}>
                        {STATUS_LABELS[detail.current_task.status as keyof typeof STATUS_LABELS] ??
                          detail.current_task.status}
                      </span>
                    ),
                  },
                ]}
              />
            ) : (
              <Dim>没有进行中的任务。</Dim>
            )}
          </Section>

          {/* ---------- 最近动作 ---------- */}
          <Section title="最近动作">
            {detail.actions.length > 0 ? (
              <ul className="office-drawer-list">
                {detail.actions.map((a) => (
                  <li key={`${a.task_id}-${a.id}`} className="office-drawer-action">
                    <span className="office-drawer-action-tool">{a.tool_name}</span>
                    <span
                      className="office-drawer-action-risk"
                      style={{ color: riskTone(a.risk_level) }}
                    >
                      {RISK_LABELS[a.risk_level]?.text ?? a.risk_level}
                    </span>
                    <span className="office-drawer-action-task">{a.task_title}</span>
                    <span className="office-drawer-action-time">
                      {a.executed_at ? a.executed_at.slice(11, 19) : '未执行'}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <Dim>他还没有执行过任何动作。</Dim>
            )}
          </Section>

          {/* ---------- 任务列表 ---------- */}
          <Section title={`任务 (${detail.recent_tasks.length})`}>
            {detail.recent_tasks.length > 0 ? (
              <ul className="office-drawer-list">
                {detail.recent_tasks.map((t) => (
                  <li key={t.task_id} className="office-drawer-task">
                    <span className="office-drawer-task-title">{t.title}</span>
                    <span style={{ color: statusTone(t.status), fontSize: 'var(--text-xs)' }}>
                      {STATUS_LABELS[t.status as keyof typeof STATUS_LABELS] ?? t.status}
                    </span>
                    {/* ⭐ demo 夹具必须被标出来 —— 否则用户会以为那是真派过的活 */}
                    {t.source === 'demo' && (
                      <Tooltip title="这是演示数据, 不是真实派单">
                        <span className="office-drawer-demo">演示</span>
                      </Tooltip>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <Dim>还没有交办过任务。</Dim>
            )}
          </Section>

          {/* ---------- 能力 / 转交 ---------- */}
          <Section title="能力与转交">
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--space-2)' }}>
              {detail.capabilities.length === 0 ? (
                /* ⚠️ 真实状态, 不是缺失: it_support 确实没有绑定任何 server,
                   语义是"只用共享知识库"。写成错误态会误导成"出问题了"。 */
                <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
                  未挂载外部系统，仅使用共享知识库
                </span>
              ) : (
                detail.capabilities.map((c) => (
                  <SemanticTag
                    key={c.server_id}
                    tone={riskTone(c.risk)}
                    title={`风险档：${RISK_LABELS[c.risk]?.text ?? c.risk}（server 级）`}
                  >
                    {c.name}
                  </SemanticTag>
                ))
              )}
            </div>
            {detail.handoff_targets.length > 0 && (
              <div
                style={{
                  marginTop: 'var(--space-3)',
                  fontSize: 'var(--text-sm)',
                  color: 'var(--text-secondary)',
                }}
              >
                可转交：{detail.handoff_targets.map((t) => nameOf(t)).join(' · ')}
              </div>
            )}
          </Section>

          {/* ---------- 统计 ---------- */}
          {/* ⭐ stats 为 null(取不到)时**整块不渲染** —— 显示 0 与"没数据"是两回事 */}
          {detail.stats && (
            <Section title="任务统计">
              <div style={{ display: 'flex', gap: 'var(--space-5)' }}>
                <Stat label="进行中" value={detail.stats.active} />
                <Stat label="7 日完成" value={detail.stats.done_7d} />
                <Stat
                  label="7 日失败"
                  value={detail.stats.failed_7d}
                  tone={detail.stats.failed_7d > 0 ? 'var(--danger)' : undefined}
                />
              </div>
            </Section>
          )}

          {/* ---------- 岗位职责 ---------- */}
          {detail.duties.length > 0 && (
            <Section title="岗位职责">
              <ul className="office-drawer-duties">
                {detail.duties.map((d) => (
                  <li key={d}>{d}</li>
                ))}
              </ul>
            </Section>
          )}

          {/* ---------- 底部: 去工作台 ---------- */}
          <div style={{ paddingTop: 'var(--space-2)' }}>
            <Button
              type="primary"
              block
              icon={<RightOutlined />}
              onClick={() => jumpToEmployee(detail.employee_id)}
            >
              进入工作台
            </Button>
          </div>
        </Space>
      )}
    </Drawer>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-2)' }}>
      <div
        style={{
          fontSize: 'var(--text-xs)',
          color: 'var(--text-tertiary)',
          letterSpacing: '0.02em',
        }}
      >
        {title}
      </div>
      {children}
    </div>
  )
}

function Dim({ children }: { children: React.ReactNode }) {
  return <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>{children}</span>
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: string }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <span className="stat-number" style={{ fontSize: 'var(--text-lg)', color: tone ?? 'var(--text-primary)' }}>
        {value}
      </span>
      <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)' }}>{label}</span>
    </div>
  )
}
