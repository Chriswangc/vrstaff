/**
 * ============================================================
 * EmployeesRoster.tsx — 员工名册卡阵 (首屏)
 * ============================================================
 *
 * 为什么首屏是它而不是大盘:
 *   员工是这套系统里唯一有"人格"的实体, 也是唯一有状态流转的实体
 *   (9 状态机 + 4 档风险 + 审批)。大盘是知识库视角的统计, 员工是
 *   执行视角的名册 —— 后者才是这个产品真正的主语。
 *
 * ⭐ 降级纪律 (本组件最容易写错的地方):
 *   后端 P2 的补齐字段 (description/avatar/status/capabilities/stats) 与
 *   前端是**分阶段**交付的。所以每个字段都必须能独立缺失:
 *   - description 缺 → 用 title 兜底, 不留白
 *   - capabilities 缺 → 说"未挂载外部系统", **不显示成错误态**
 *   - stats 缺 → 不渲染统计行, 不显示 0 (0 与"没数据"是两回事)
 *   - status 缺 → 状态灯不渲染, 不猜
 */

import { useEffect, useMemo } from 'react'
import { Empty } from 'antd'
import { EmployeeAvatar } from './EmployeeAvatar'
import EmployeeStatusChip from './EmployeeStatusChip'
import { useWorkforceStore, RISK_LABELS } from '../stores/workforce'
import { useNavigationStore } from '../stores/navigation'
import { RISK_TONE_BY_RISK } from './employeesTokens'
import type { EmployeeItem } from '../api/tasks'

function EmployeeCard({ employee, nameOf }: { employee: EmployeeItem; nameOf: (id: string) => string }) {
  const jumpToEmployee = useNavigationStore((s) => s.jumpToEmployee)

  const caps = employee.capabilities ?? []
  const stats = employee.stats
  const handoff = employee.handoff_targets ?? []

  return (
    // ⭐ 用 div+role=button 而不是 <button>: <button> 的内容模型只允许
    //   phrasing content, 而卡片里有 <dl>/<dt>/<dd> 这些 block 元素 —— 无效 HTML。
    //   一句话总之: 语义上它是链接, 只需要可焦点 + 键盘可达。
    <div
      role="button"
      tabIndex={0}
      onClick={() => jumpToEmployee(employee.employee_id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          jumpToEmployee(employee.employee_id)
        }
      }}
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'stretch',
        textAlign: 'left',
        gap: 'var(--space-3)',
        padding: 'var(--space-4)',
        background: 'var(--bg-subtle)',
        border: '1px solid var(--border-default)',
        borderRadius: 'var(--radius-lg)',
        cursor: 'pointer',
        font: 'inherit',
        color: 'inherit',
        minWidth: 0,
        WebkitUserSelect: 'none',
        userSelect: 'none',
      }}
      className="panel-hover"
      data-testid={`employee-card-${employee.employee_id}`}
    >
      {/* 头部: 头像 + 姓名 + 状态徽标 */}
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, minWidth: 0 }}>
        <EmployeeAvatar
          employeeId={employee.avatar || employee.employee_id}
          size={48}
          status={employee.status}
          title={employee.display_name}
        />
        <div style={{ minWidth: 0, flex: 1 }}>
          <div
            style={{
              fontFamily: 'var(--font-display)',
              fontSize: 'var(--text-lg)',
              fontWeight: 600,
              letterSpacing: '-0.01em',
              color: 'var(--text-primary)',
              lineHeight: 1.3,
            }}
          >
            {employee.display_name}
          </div>
          <div style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)', marginTop: 'var(--space-1)' }}>
            {employee.title || '未声明岗位'}
          </div>
        </div>
        {/* 工作状态徽标: busy 的点带呼吸动画(数据来自 /api/employees 实时推导) */}
        <EmployeeStatusChip status={employee.status} />
      </div>

      {/* 职责: description 缺失时用 title 兜底, 绝不留白 */}
      <div
        style={{
          fontSize: 'var(--text-sm)',
          color: 'var(--text-secondary)',
          lineHeight: 1.6,
          minHeight: 40,
        }}
      >
        {employee.description || `${employee.title || '该员工'}的职责尚未在名册中声明。`}
      </div>

      <div style={{ height: 1, background: 'var(--border-subtle)' }} />

      {/* 能力 / 转交 / 任务 */}
      <dl style={{ margin: 0, display: 'flex', flexDirection: 'column', gap: 8, minWidth: 0 }}>
        <Row label="能力">
          {caps.length === 0 ? (
            /* ⚠️ 真实状态, 不是缺失: it_support 确实没有绑定任何 server,
               语义是"只用共享知识库"。写成错误态会误导成"出问题了"。 */
            <span style={{ color: 'var(--text-tertiary)' }}>未挂载外部系统，仅使用共享知识库</span>
          ) : (
            <span style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--space-2)', minWidth: 0 }}>
              {caps.map((c) => (
                <span
                  key={c.server_id}
                  title={`风险档：${RISK_LABELS[c.risk]?.text ?? c.risk}（server 级）`}
                  style={{
                    fontSize: 'var(--text-xs)',
                    color: RISK_TONE_BY_RISK[c.risk] ?? 'var(--text-tertiary)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: 'var(--radius-sm)',
                    padding: '1px 6px',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {c.name}
                </span>
              ))}
            </span>
          )}
        </Row>

        {handoff.length > 0 && (
          <Row label="转交">
            <span style={{ color: 'var(--text-secondary)' }}>
              {handoff.map((t) => nameOf(t)).join(' · ')}
            </span>
          </Row>
        )}

        {/* stats 缺失时整行不渲染 —— 显示 0 与"没有数据"是两回事 */}
        {stats && (stats.active > 0 || stats.done_7d > 0 || stats.failed_7d > 0) && (
          <Row label="任务">
            <span className="stat-number" style={{ color: 'var(--text-secondary)' }}>
              {stats.active > 0 && <>进行中 {stats.active}</>}
              {stats.active > 0 && (stats.done_7d > 0 || stats.failed_7d > 0) && ' · '}
              {stats.done_7d > 0 && <>7 日完成 {stats.done_7d}</>}
              {stats.failed_7d > 0 && (
                <>
                  {stats.done_7d > 0 && ' · '}
                  <span style={{ color: 'var(--danger)' }}>失败 {stats.failed_7d}</span>
                </>
              )}
            </span>
          </Row>
        )}
      </dl>
    </div>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', gap: 'var(--space-2)', alignItems: 'baseline', minWidth: 0 }}>
      <dt
        style={{
          flexShrink: 0,
          width: 32,
          fontSize: 'var(--text-xs)',
          color: 'var(--text-tertiary)',
          letterSpacing: '0.04em',
        }}
      >
        {label}
      </dt>
      <dd style={{ margin: 0, minWidth: 0, fontSize: 'var(--text-sm)' }}>{children}</dd>
    </div>
  )
}

export default function EmployeesRoster() {
  const employees = useWorkforceStore((s) => s.employees)
  const loading = useWorkforceStore((s) => s.loadingRoster)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)

  useEffect(() => {
    if (employees.length === 0) void loadRoster()
  }, [employees.length, loadRoster])

  // employee_id -> 展示名, 供"转交"目标解析。
  // ⚠️ 后端已保证排序稳定, 所以卡片顺序与侧栏顺序一致, 用户不会
  //   在两处看到不同的排列顺序。
  const nameOf = useMemo(() => {
    const map = new Map(employees.map((e) => [e.employee_id, e.display_name]))
    return (id: string) => map.get(id) ?? id
  }, [employees])

  if (loading && employees.length === 0) {
    // 骨架形状对齐真实卡片布局 (头像块 + 名字行 + 职责两行) ——
    // 通用 spinner 不传达"即将出现什么", 骨架传达 (Rule: loader 即布局预览)。
    // 5 张 = 名册满编数量, 交错入场沿用 .stagger-in 的节奏。
    return (
      <div
        style={{
          padding: 'var(--space-6)',
          maxWidth: 'var(--content-max-width)',
          margin: '0 auto',
          width: '100%',
        }}
      >
        <div style={{ marginBottom: 'var(--space-5)' }}>
          <div className="skeleton" style={{ width: 128, height: 24 }} />
        </div>
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))',
            gap: 'var(--space-4)',
          }}
        >
          {[0, 1, 2, 3, 4].map((i) => (
            <div
              key={i}
              className="stagger-in"
              style={{
                ...({ '--stagger': i } as React.CSSProperties),
                padding: 'var(--space-4)',
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border-default)',
                borderRadius: 'var(--radius-lg)',
              }}
            >
              <div style={{ display: 'flex', gap: 12, marginBottom: 'var(--space-3)' }}>
                <div className="skeleton" style={{ width: 48, height: 48, flexShrink: 0 }} />
                <div style={{ flex: 1, paddingTop: 2 }}>
                  <div className="skeleton" style={{ width: '58%', height: 16, marginBottom: 8 }} />
                  <div className="skeleton" style={{ width: '42%', height: 12 }} />
                </div>
              </div>
              <div className="skeleton" style={{ height: 12, marginBottom: 8 }} />
              <div className="skeleton" style={{ width: '86%', height: 12 }} />
              <div
                style={{
                  height: 1,
                  background: 'var(--border-subtle)',
                  margin: 'var(--space-3) 0',
                }}
              />
              <div className="skeleton" style={{ width: '64%', height: 11 }} />
            </div>
          ))}
        </div>
      </div>
    )
  }

  if (employees.length === 0) {
    return (
      <Empty
        style={{ padding: '80px 24px' }}
        description={
          <span style={{ color: 'var(--text-secondary)' }}>
            名册还没有员工。
            <br />
            员工由后端 <code style={{ color: 'var(--brand-text)' }}>app/domain/employees_profiles/</code>{' '}
            的 profile 声明注册 —— 放一个带 <code>EMPLOYEE</code> 的模块进去重启即可出现在这里。
          </span>
        }
      />
    )
  }

  return (
    <div
      style={{
        padding: 'var(--space-6)',
        maxWidth: 'var(--content-max-width)',
        margin: '0 auto',
        width: '100%',
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'baseline',
          justifyContent: 'space-between',
          marginBottom: 'var(--space-5)',
        }}
      >
        <h1
          style={{
            margin: 0,
            fontFamily: 'var(--font-display)',
            fontSize: 'var(--text-2xl)',
            fontWeight: 600,
            letterSpacing: '-0.02em',
            color: 'var(--text-primary)',
          }}
        >
          虚拟员工
        </h1>
        <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
          点任意员工进入他的工作台
        </span>
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))',
          gap: 'var(--space-4)',
        }}
      >
        {employees.map((e) => (
          <EmployeeCard key={e.employee_id} employee={e} nameOf={nameOf} />
        ))}
      </div>
    </div>
  )
}
