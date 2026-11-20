/**
 * ============================================================
 * OfficeEmployeeDrawer.tsx — 某位员工的工作状态详情(正文)
 * ============================================================
 *
 * ⭐⭐ 8-W: 本文件现在只提供**正文** (OfficeEmployeeDetailBody),
 *   **不再**自带抽屉外壳 —— 外壳统一归 AppDrawer (见下面的注释)。
 *   文件名保留是为了不牵动一大片 import; 内容职责已改成"抽屉正文"。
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

import { Button, Spin, Descriptions, Space, Tooltip } from 'antd'
import { RightOutlined } from '@ant-design/icons'
import { EmployeeAvatar } from './EmployeeAvatar'
import PageEmpty from './PageEmpty'
import { SemanticTag } from './SemanticTag'
import { WORK_STATE_LABELS, STATUS_LABELS, RISK_LABELS } from '../stores/workforce'
import { workStateTone, statusTone, riskTone } from '../theme/semantic'
import { useNavigationStore } from '../stores/navigation'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import type { OfficeEmployeeDetail } from '../api/office'
import { cssVars } from '../theme/cssVars'

/**
 * ⭐⭐ 员工详情**正文** (不含抽屉外壳) —— 2026-10-29 双模块 IA 重塑。
 *
 * 为什么要把正文从 `<Drawer>` 里拆出来:
 *   全局抽屉 AppDrawer 已经提供了一个 `<Drawer>` (标题/宽度/开合都归它管),
 *   如果这里再套一层, 就成了**嵌套抽屉**:
 *     · 内层抽屉通过 portal 挂到 body, 不在外层抽屉的内容区里
 *     · 于是外层抽屉**看起来是空的**(只有标题), 用户的点击也落在内层
 *     · 实测(2026-10-29 浏览器级回归): 外层 `app-drawer-employee`
 *       里只有「员工详情」四个字, 员工姓名/状态/动作流水全都不在里面
 *   ⇒ 抽屉**外壳**归 AppDrawer, 抽屉**内容**归本组件。两者不重复。
 *
 * ⚠️ 身份卡(头像 + 姓名 + 岗位)放在正文里而不是外壳标题里 ——
 *   这样"挂在全局抽屉里"(AppDrawer)呈现的**就是**唯一一种长相,
 *   不会出现两套长相各自漂移。
 *
 * ⭐⭐⭐ 8-W: 本文件此前还导出过一个**自带外壳**的默认导出
 *   (OfficeEmployeeDrawer), 生产代码**零引用** ——
 *   员工详情只有"全局抽屉"这一条路。
 *   ⇒ 8-W 把它**删掉**:
 *     · 它是全仓第 5 个 <Drawer> 外壳, 却不带 mask={false}
 *       ⇒ 「抽屉一律非模态」这条规则只能靠注释, 守不住;
 *     · 而"独立复用"这个理由**不成立**: 没有任何调用方。
 *   留下一个"看起来能用、其实没人用、还违反家族规则"的外壳,
 *   比留着它更危险。
 */
export function OfficeEmployeeDetailBody({
  detail,
  loading,
  error,
  nameOf,
  onRetry,
}: {
  detail: OfficeEmployeeDetail | null
  loading: boolean
  error: string | null
  nameOf: (id: string) => string
  onRetry: () => void
}) {
  const jumpToEmployee = useNavigationStore((s) => s.jumpToEmployee)

  const state = detail?.work_state ?? 'unknown'
  const isPending = state === 'awaiting_approval'
  const showPendingBadge = (detail?.waiting_approval_count ?? 0) > 0 && !isPending

  // ⭐⭐ 批次 8-T: 「这个员工没有活干」与「查不出来」是两件事 ——
  //   后端的任务明细查询失败时 (app/api/tasks.py 里 degraded=True),
  //   active_tasks / recent_tasks / actions 全是空的, 而三段文案原来照样写
  //   「没有进行中的任务」「他还没有执行过任何动作」「还没有交办过任务」
  //   ⇒ **一次数据库故障被读成"这个人从没干过活"**。
  //   ⇒ 三段明细共用一个降级信号 (后端失败时它们**同时**取不到)。
  // ⚠️⚠️ 可选链必须**逐层写全** (detail?.active_tasks?.length):
  //   只写 detail?.active_tasks.length 时, 载荷一旦缺这个字段就是 TypeError
  //   ⇒ 抽屉正文整块抛错白掉 (姓名/岗位/三段明细全看不见) ——
  //   那是"取不到"被渲染成"空白", 比说错话更糟 (8-T 实测踩到)。
  const detailActiveTasks = detail?.active_tasks
  const detailRecentTasks = detail?.recent_tasks
  const detailActions = detail?.actions
  // ⭐ 三段明细**同源** (后端 tasks.py 里一个 try 块查三次) ⇒ 一起取不到;
  //   **缺字段**同样意味着"取不到", 不能落回「没有进行中的任务。」
  //   —— 那是在把一次取不到说成"这人从没干过活"。
  const detailArraysMissing =
    !!detail && (!detailActiveTasks || !detailRecentTasks || !detailActions)

  const taskDetailPhase = fetchPhase({
    degraded: (detail?.degraded ?? false) || detailArraysMissing,
    count:
      (detailActiveTasks?.length ?? 0) +
      (detailRecentTasks?.length ?? 0) +
      (detailActions?.length ?? 0),
  })
  const taskDetailDegraded = taskDetailPhase === 'degraded'

  // ⭐⭐ 2026-10-31 批次 8-U: 标题里的数是**任务总数**(后端下发的 task_total),
  //   **不是**"列表里有几条"(recent_tasks 只有最近 20 条) ——
  //   此前写「任务 (recent_tasks.length)」⇒ 这位员工有 137 条任务时,
  //   界面显示「任务 (20)」⇒ 一句关于现实的假话。
  //   ⇒ 总数与"显示了几条"**分开说**; 降级时只说「任务」, 不说「共 0 条」。
  const shownTaskCount = detailRecentTasks?.length ?? 0
  const taskTotal = detail?.task_total ?? null
  const taskListTitle = taskDetailDegraded
    ? '任务'
    : taskTotal == null
      ? `任务 (${shownTaskCount})`
      : shownTaskCount < taskTotal
        ? `任务 (共 ${taskTotal} 条 · 显示最近 ${shownTaskCount} 条)`
        : `任务 (共 ${taskTotal} 条)`

  return (
    <>
      {/* ---------- 身份卡: 点谁看谁 (抽屉开着也认得出是谁) ---------- */}
      {detail && (
        <div
          className="oed-block oed-block--d-flex-ai-center-g-12-pb-space-3-mb-space-3-bdb--f3si80"
        >
          <EmployeeAvatar
            employeeId={detail.avatar || detail.employee_id}
            size={40}
            title={detail.display_name}
          />
          <div className="oed-box oed-box--mw-0">
            {/* ⭐⭐ 8-W: 加一个**稳定锚点** —— 浏览器级用例要断言"抽屉里显示的是
                **那个人**", 而整个抽屉里还**合法地**出现着别的员工的名字
                (「可转交：IT 服务台 · HR 助理 · 财务专员 · …」那份名单)
                ⇒ 否定断言必须**只盯这个人的名字**, 不能扫整个抽屉。
                ⇒ 与 DocumentDetailPanel 的 `document-detail-name` 同款做法。 */}
            <div className="oed-text oed-text--fw-600-fs-base" data-testid="employee-detail-name">
              {detail.display_name}
            </div>
            <div className="oed-text-fs oed-text-fs--fs-xs-c-muted">
              {detail.title}
            </div>
          </div>
        </div>
      )}

      {loading && !detail && (
        <div className="oed-block-jc oed-block-jc--d-flex-jc-center-p-48px-0">
          <Spin size="small" />
        </div>
      )}

      {/* ⭐ 详情取不到 → 显式错误 + 重试。绝不渲染成空列表。 */}
      {error && !loading && (
        <Space direction="vertical" size={12} className="fe-control-full">
          <PageEmpty
            size="panel"
            description={
              <span className="oed-text-c oed-text-c--c-secondary">
                取不到这位员工的详情
                <br />
                <span className="oed-text-c-2 oed-text-c-2--c-muted-fs-xs">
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
        <Space direction="vertical" size={20} className="fe-control-full">
          {/* ---------- 状态 ---------- */}
          <div className="oed-row oed-row--d-flex-ai-center-g-8-fw2-wrap">
            <span className="oed-text-fs-2 oed-text-fs-2--fs-sm fe-color" style={cssVars({ '--fe-color': workStateTone(state) })}>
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

          {/* ⭐⭐ 批次 8-T: 降级时把"取不到"说清楚 ——
              下面的三段明细在降级时是**空的**, 但那个空是"算不出来",
              不是"这个员工没有活干"。⇒ 显式给一句降级说明。 */}
          {taskDetailDegraded && <FetchNotice phase="degraded" compact />}

          {detail.description && (
            <div className="oed-text-fs-3 oed-text-fs-3--fs-sm-c-secondary">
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
                      <span className="fe-color" style={cssVars({ '--fe-color': statusTone(detail.current_task.status) })}>
                        {STATUS_LABELS[detail.current_task.status as keyof typeof STATUS_LABELS] ??
                          detail.current_task.status}
                      </span>
                    ),
                  },
                ]}
              />
            ) : (
              <Dim>{taskDetailDegraded ? '—' : '没有进行中的任务。'}</Dim>
            )}
          </Section>

          {/* ---------- 最近动作 ---------- */}
          <Section title="最近动作">
            {(detailActions?.length ?? 0) > 0 ? (
              <ul className="office-drawer-list">
                {(detailActions ?? []).map((a) => (
                  <li key={`${a.task_id}-${a.id}`} className="office-drawer-action">
                    <span className="office-drawer-action-tool">{a.tool_name}</span>
                    <span
                      className="office-drawer-action-risk fe-color"
                      style={cssVars({ '--fe-color': riskTone(a.risk_level) })}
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
              <Dim>{taskDetailDegraded ? '—' : '他还没有执行过任何动作。'}</Dim>
            )}
          </Section>

          {/* ---------- 任务列表 ---------- */}
          <Section title={taskListTitle}>
            {(detailRecentTasks?.length ?? 0) > 0 ? (
              <ul className="office-drawer-list">
                {(detailRecentTasks ?? []).map((t) => (
                  <li key={t.task_id} className="office-drawer-task">
                    <span className="office-drawer-task-title">{t.title}</span>
                    <span className="oed-text-fs-4 oed-text-fs-4--fs-xs fe-color" style={cssVars({ '--fe-color': statusTone(t.status) })}>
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
              <Dim>{taskDetailDegraded ? '—' : '还没有交办过任务。'}</Dim>
            )}
          </Section>

          {/* ---------- 能力 / 转交 ---------- */}
          <Section title="能力与转交">
            <div className="oed-row-g oed-row-g--d-flex-fw2-wrap-g-space-2">
              {detail.capabilities.length === 0 ? (
                /* ⚠️ 真实状态, 不是缺失: it_support 确实没有绑定任何 server,
                   语义是"只用共享知识库"。写成错误态会误导成"出问题了"。 */
                <span className="oed-text-fs-5 oed-text-fs-5--fs-sm-c-muted">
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
                className="oed-box-mt oed-box-mt--mt-space-3-fs-sm-c-secondary"
              >
                可转交：{detail.handoff_targets.map((t) => nameOf(t)).join(' · ')}
              </div>
            )}
          </Section>

          {/* ---------- 统计 ---------- */}
          {/* ⭐ stats 为 null(取不到)时**整块不渲染** —— 显示 0 与"没数据"是两回事 */}
          {detail.stats && (
            <Section title="任务统计">
              <div className="oed-row-g-2 oed-row-g-2--d-flex-g-space-5">
                <Stat label="进行中" value={detail.stats.active} />
                {/* ⭐⭐ 2026-10-30 批次 8-P: 窗口天数由后端下发
                    (stats.window_days), 前端**不写死「7 日」** ——
                    写死就是第二份真相源(与名册卡同一个纪律, 两个渲染点都要改)。
                    ⚠️ 窗口拿不到 ⇒ 这两项**不显示**(窗口未知就报未知)。 */}
                {detail.stats.window_days != null && (
                  <>
                    <Stat label={`${detail.stats.window_days} 日完成`} value={detail.stats.done_7d} />
                    <Stat
                      label={`${detail.stats.window_days} 日失败`}
                      value={detail.stats.failed_7d}
                      tone={detail.stats.failed_7d > 0 ? 'var(--danger)' : undefined}
                    />
                  </>
                )}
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
          <div className="oed-box-pt oed-box-pt--pt-space-2">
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
    </>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="oed-col oed-col--d-flex-fd-col-g-space-2">
      <div
        className="oed-text-fs-6 oed-text-fs-6--fs-xs-c-muted-ls-0d02em"
      >
        {title}
      </div>
      {children}
    </div>
  )
}

function Dim({ children }: { children: React.ReactNode }) {
  return <span className="oed-text-fs-5 oed-text-fs-5--fs-sm-c-muted">{children}</span>
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: string }) {
  return (
    <div className="oed-col-g oed-col-g--d-flex-fd-col-g-2">
      <span className="stat-number stat-number--fs-lg fe-color" style={cssVars({ '--fe-color': tone ?? 'var(--text-primary)' })}>
        {value}
      </span>
      <span className="oed-text-fs oed-text-fs--fs-xs-c-muted">{label}</span>
    </div>
  )
}
