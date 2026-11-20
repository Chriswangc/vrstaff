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
import { EmployeeAvatar } from './EmployeeAvatar'
import EmployeeStatusChip from './EmployeeStatusChip'
import DemoBadge, { splitDemoSuffix } from './DemoBadge'
import PageEmpty from './PageEmpty'
import { useWorkforceStore, RISK_LABELS } from '../stores/workforce'
import { useNavigationStore } from '../stores/navigation'
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import type { EmployeeItem } from '../api/tasks'
import { cssVars } from '../theme/cssVars'

/**
 * ⭐ 能力名里的「(demo)」后缀 —— 识别与剥离规则住在 DemoBadge.tsx
 *   (名册页与员工工作台共用同一份: 演示数据的认法只写一处)。
 */
function EmployeeCard({ employee, nameOf }: { employee: EmployeeItem; nameOf: (id: string) => string }) {
  const jumpToEmployee = useNavigationStore((s) => s.jumpToEmployee)

  const caps = employee.capabilities ?? []
  const stats = employee.stats
  const handoff = employee.handoff_targets ?? []
  // ⭐⭐ 2026-10-30 批次 8-P: 「完成 / 失败」的**窗口天数由后端下发**
  //   (EmployeeStats.window_days)。此前这里写死「7 日」⇒ 第二份真相源:
  //   改后端窗口只改得到一半, 界面上会继续挂着 7 日而数是另一个窗口的。
  // ⚠️ 窗口**拿不到**时这两项**不显示** —— 窗口未知就报未知,
  //   不许回落成写死的 7(与「unknown 必须存在」同一族)。
  const win = stats?.window_days ?? null
  const showDone = win != null && (stats?.done_7d ?? 0) > 0
  const showFailed = win != null && (stats?.failed_7d ?? 0) > 0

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
      className="panel-hover panel-hover--d-flex-fd-col-ai-stretch-ta-left-g-space-3-p-spa-1u7g4m"
      data-testid={`employee-card-${employee.employee_id}`}
    >
      {/* 头部: 头像 + 姓名 + 状态徽标 */}
      <div className="roster-block roster-block--d-flex-ai-start-g-12-mw-0">
        <EmployeeAvatar
          employeeId={employee.avatar || employee.employee_id}
          size={48}
          status={employee.status}
          title={employee.display_name}
        />
        <div className="roster-block-fx roster-block-fx--mw-0-fx-1">
          <div
            className="roster-text roster-text--ff-font-display-fs-lg-fw-600-ls-0d01em-c-primary-lh-1d3"
          >
            {employee.display_name}
          </div>
          {/* ⭐⭐ 2026-11-19 批次 UX-v3 (PRD F-12): **同一个人的名字只写一遍**。
              此前姓名与岗位同名时 (「财务专员 / 财务专员」, 多数员工如此)
              卡头把同一句话写了两遍 —— 而左栏那一行的名字也写着它
              ⇒ 同一个人的身份在界面上出现三次。
              ⇒ 现在: 岗位与姓名**相同就不渲染第二行** (与办公室名牌
                同一条纪律, 见 OfficeDesk.tsx)。 */}
          {(employee.title || '未声明岗位') !== employee.display_name && (
            <div className="roster-box roster-box--fs-sm-c-secondary-mt-space-1">
              {employee.title || '未声明岗位'}
            </div>
          )}
        </div>
        {/* 工作状态徽标: busy 的点带呼吸动画(数据来自 /api/employees 实时推导) */}
        <EmployeeStatusChip status={employee.status} />
      </div>

      {/* 职责: description 缺失时用 title 兜底, 绝不留白 */}
      <div
        className="roster-box-lh roster-box-lh--fs-sm-c-secondary-lh-1d6-mh-40"
      >
        {employee.description || `${employee.title || '该员工'}的职责尚未在名册中声明。`}
      </div>

      <div className="roster-box-h roster-box-h--h-1-bg-border-subtle" />

      {/* 能力 / 转交 / 任务 */}
      <dl className="roster-block-m roster-block-m--m-0-d-flex-fd-col-g-8-mw-0">
        <Row label="能力">
          {caps.length === 0 ? (
            /* ⚠️ 真实状态, 不是缺失: it_support 确实没有绑定任何 server,
               语义是"只用共享知识库"。写成错误态会误导成"出问题了"。 */
            <span className="roster-text-c roster-text-c--c-muted">未挂载外部系统，仅使用共享知识库</span>
          ) : (
            <span className="roster-block-fw2 roster-block-fw2--d-flex-fw2-wrap-g-space-2-mw-0 roster-cap-chips">
              {caps.map((c) => {
                /* ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P0-11 / R-1):
                   能力 chip 此前把 "(demo)" 当普通文本渲染, 且**按 risk 档染色**
                   (实测: 同一排里橙红字 / 红字 / 灰字混着) ⇒ 用户读成
                   "这几个能力出错了"。
                   ⇒ 现在: 演示标记走 **DemoBadge**, 文字色**统一中性**
                   (risk 档信息留在 title 里, 需要时能查)。 */
                const { label, isDemo } = splitDemoSuffix(c.name)
                return (
                  <span
                    key={c.server_id}
                    title={`风险档：${RISK_LABELS[c.risk]?.text ?? c.risk}（server 级）`}
                    className="roster-box-fs roster-box-fs--fs-xs-bd-1px-solid-var-border-subtle-br-radius-s-1ezc79 roster-cap-chip"
                  >
                    {label}
                    {isDemo && <DemoBadge title="演示档：该能力为演示数据，未接真实业务系统" />}
                  </span>
                )
              })}
            </span>
          )}
        </Row>

        {handoff.length > 0 && (
          <Row label="转交">
            <span className="roster-text-c-2 roster-text-c-2--c-secondary">
              {handoff.map((t) => nameOf(t)).join(' · ')}
            </span>
          </Row>
        )}

        {/* stats 缺失时整行不渲染 —— 显示 0 与"没有数据"是两回事 */}
        {stats && (stats.active > 0 || showDone || showFailed) && (
          <Row label="任务">
            <span className="stat-number stat-number--c-secondary" >
              {stats.active > 0 && <>进行中 {stats.active}</>}
              {stats.active > 0 && (showDone || showFailed) && ' · '}
              {showDone && <>{win} 日完成 {stats.done_7d}</>}
              {showFailed && (
                <>
                  {showDone && ' · '}
                  <span className="roster-text-c-3 roster-text-c-3--c-danger">
                    {win} 日失败 {stats.failed_7d}
                  </span>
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
    <div className="roster-block-g roster-block-g--d-flex-g-space-2-ai-baseline-mw-0">
      <dt
        className="roster-box-fs2 roster-box-fs2--fs2-0-w-32-fs-xs-c-muted-ls-0d04em"
      >
        {label}
      </dt>
      <dd className="roster-box-m roster-box-m--m-0-mw-0-fs-sm">{children}</dd>
    </div>
  )
}

/**
 * ⭐ 主管卡 (2026-10-26): 主管**不是** EmployeeSpec(他是编排者, 不是岗位 ——
 *   进员工注册表会生成 consult_chief 这类错误工具), 所以他不出现在
 *   /api/employees 里, 而是名册上一张**固定的**置顶卡。
 *   卡片点击 = 进入主管对话(chat 视图) —— 不带 employee_id 的对话正是
 *   走 supervisor 主管链路, 与后端语义一一对应。
 */
function ChiefCard() {
  const jumpToView = useNavigationStore((s) => s.jumpToView)

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => jumpToView('chief')}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          jumpToView('chief')
        }
      }}
      className="panel-hover panel-hover--d-flex-fd-col-ai-stretch-ta-left-g-space-3-p-spa-1h5b4x"
      data-testid="chief-card"
    >
      <div className="roster-block roster-block--d-flex-ai-start-g-12-mw-0">
        <EmployeeAvatar employeeId="chief" size={48} title="主管" />
        <div className="roster-block-fx roster-block-fx--mw-0-fx-1">
          <div
            className="roster-text roster-text--ff-font-display-fs-lg-fw-600-ls-0d01em-c-primary-lh-1d3"
          >
            主管
          </div>
          <div className="roster-box roster-box--fs-sm-c-secondary-mt-space-1">
            总调度
          </div>
        </div>
        <EmployeeStatusChip status="busy" />
      </div>

      <div
        className="roster-box-lh roster-box-lh--fs-sm-c-secondary-lh-1d6-mh-40"
      >
        团队的主管：把您的问题派给最合适的专业 Agent 或虚拟员工，必要时向员工发起咨询并综合作答。有任何问题直接找他。
      </div>

      <div className="roster-box-h roster-box-h--h-1-bg-border-subtle" />

      <dl className="roster-block-m roster-block-m--m-0-d-flex-fd-col-g-8-mw-0">
        <Row label="团队">
          <span className="roster-text-c-2 roster-text-c-2--c-secondary">名册全体岗位（可咨询任意员工）</span>
        </Row>
        <Row label="对话">
          <span className="roster-text-c-4 roster-text-c-4--c-brand-text">点这里 → 主管首页</span>
        </Row>
      </dl>
    </div>
  )
}

export default function EmployeesRoster() {
  const employees = useWorkforceStore((s) => s.employees)
  const loading = useWorkforceStore((s) => s.loadingRoster)
  const rosterError = useWorkforceStore((s) => s.rosterError)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)

  // ⭐⭐ 「名册是空的」与「名册取不到」是两件事 (批次 8-T):
  //   以前这里只判 employees.length === 0 ⇒ 请求挂了也显示「名册还没有员工」,
  //   还附了一份**错误的修复指引**(让用户去改后端 profile 重启) ——
  //   而真相是网络/500。⇒ 走共享判定, 失败态单独说。
  const phase = fetchPhase({ loading, error: rosterError, count: employees.length })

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

  /**
   * ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P1-9 / R-2): 名册页**汇总条**。
   *
   * 此前页头只有一句「点任意员工进入他的工作台」⇒ 首屏 345px 纯空白,
   * 用户读不出"这一屏到底有多少人、各自什么状态"。
   *
   * ⭐ 口径纪律:
   *   · 「在册」= 名册里的员工数 (employees.length) —— 主管卡不算"在册"
   *     (主管不是 EmployeeSpec, 见 ChiefCard 的注释);
   *   · 状态分布**只数 work_state 已知的人**: 一个都没有时**整段不显示**
   *     —— 「取不到 ≠ 没有」(老后端/降级时 work_state 是 undefined,
   *     这时写「0 执行中」就是把"算不出来"说成"没有")。
   */
  const rosterSummary = useMemo(() => {
    const known = employees.filter((e) => e.work_state != null)
    return {
      total: employees.length,
      known: known.length,
      running: known.filter((e) => e.work_state === 'running').length,
      pending: known.filter((e) => e.work_state === 'awaiting_approval').length,
      idle: known.filter((e) => e.work_state === 'idle').length,
    }
  }, [employees])

  if (loading && employees.length === 0) {
    // 骨架形状对齐真实卡片布局 (头像块 + 名字行 + 职责两行) ——
    // 通用 spinner 不传达"即将出现什么", 骨架传达 (Rule: loader 即布局预览)。
    // 5 张 = 名册满编数量, 交错入场沿用 .stagger-in 的节奏。
    return (
      <div className="roster-box-p">
        <div className="roster-box-mb roster-box-mb--mb-space-5">
          <div className="skeleton skeleton--w-128-h-24" />
        </div>
        <div
          className="roster-row roster-row--d-grid-gtc-repeat-auto-fill-minmax-300px-1fr-g-space-4"
        >
          {[0, 1, 2, 3, 4].map((i) => (
            <div
              key={i}
              className="stagger-in stagger-in--p-space-4-bg-bg-subtle-bd-1px-solid-var-border-d-159rlg"
              style={cssVars({ '--stagger': i })}
            >
              <div className="roster-block-mb roster-block-mb--d-flex-g-12-mb-space-3">
                <div className="skeleton skeleton--w-48-h-48-fs2-0" />
                <div className="roster-block-fx-2 roster-block-fx-2--fx-1-pt-2">
                  <div className="skeleton skeleton--w-58pct-h-16-mb-8" />
                  <div className="skeleton skeleton--w-42pct-h-12" />
                </div>
              </div>
              <div className="skeleton skeleton--h-12-mb-8" />
              <div className="skeleton skeleton--w-86pct-h-12" />
              <div
                className="roster-box-h-2 roster-box-h-2--h-1-bg-border-subtle-m-var-space-3-0"
              />
              <div className="skeleton skeleton--w-64pct-h-11" />
            </div>
          ))}
        </div>
      </div>
    )
  }

  if (phase === 'error') {
    return (
      <FetchNotice
        phase={phase}
        error={rosterError}
        onRetry={() => void loadRoster()}
      />
    )
  }

  if (phase === 'empty') {
    // ⭐ 空态与填充态共用同一个页面容器（.roster-box-p 自带水平留白与
    //   限宽居中）—— PageEmpty 只给上下留白, 水平归宿主, 两态同一条左缘轴。
    return (
      <div className="roster-box-p">
        <PageEmpty
          description={
            <span>
              名册还没有员工。
              <br />
              员工由后端 <code>app/domain/employees_profiles/</code>{' '}
              的 profile 声明注册 —— 放一个带 <code>EMPLOYEE</code> 的模块进去重启即可出现在这里。
            </span>
          }
        />
      </div>
    )
  }

  return (
    <div className="roster-box-p">
      <div
        className="roster-block-ai roster-block-ai--d-flex-ai-baseline-jc-between-mb-space-5"
      >
        <h1
          className="roster-box-m-2 roster-box-m-2--m-0-ff-font-display-fs-text-2xl-fw-600-ls-0d02em-1bwyws"
        >
          虚拟员工
        </h1>
        <div className="roster-head-meta">
          {/* 汇总条 (P1-9): 「N 人在册 · …」 —— 数据全部来自名册本身 */}
          <span className="roster-summary" data-testid="roster-summary">
            {rosterSummary.total} 人在册
            {rosterSummary.known > 0 && (
              <>
                {' · '}
                {rosterSummary.running} 执行中
                {' · '}
                {rosterSummary.pending} 等审批
                {' · '}
                {rosterSummary.idle} 空闲
              </>
            )}
          </span>
          <span className="roster-text-fs roster-text-fs--fs-sm-c-muted">
            点任意员工进入他的工作台
          </span>
        </div>
      </div>

      <div
        className="roster-row roster-row--d-grid-gtc-repeat-auto-fill-minmax-300px-1fr-g-space-4"
      >
        <ChiefCard />
        {employees.map((e) => (
          <EmployeeCard key={e.employee_id} employee={e} nameOf={nameOf} />
        ))}
      </div>
    </div>
  )
}
