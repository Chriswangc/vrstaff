/**
 * OrchestrationPage.tsx — 页③ Agent 任务编排 (Supervisor 多智能体)
 *
 * brief 页③: LangGraph 流程图画布 (节点按类型着色) + 画布侧边 ActionBus
 *           审计流水面板 (幂等ID/风险等级/执行人/时间戳/成本trace,
 *           高风险高亮 + 提交审批入口) + 任务台。
 *
 * 页签划分 (强信息隔离 —— brief 设计禁忌: 检索/任务/审计不混一个视图):
 *   · 编排画布   → DagCanvas (真实 22 节点拓扑快照, 2026-10-27 重导)
 *   · 审计流水   → ActionBus 审计面板 (**真实数据**: task_actions 表,
 *                  含幂等键与风险档; 成本 per-action 无端点 → 不显示,
 *                  FinOps 在页⑤的 LlmCostPanel)
 *   · 任务台     → WorkforceView(initialTab='tasks') 既有组件归位
 */

import { useEffect, useMemo, useState } from 'react'
import { Button, Segmented, Table, Tooltip } from 'antd'
import { ReloadOutlined, AuditOutlined } from '@ant-design/icons'
import DagCanvas from './DagCanvas'
import { DAG_NODES } from './dagTopology'
import WorkforceView from '../WorkforceView'
import SemanticTag from '../SemanticTag'
import PageEmpty from '../PageEmpty'
import CodePane from '../CodePane'
import { riskTone, actionTone } from '../../theme/semantic'
import { RISK_LABELS, ACTION_LABELS, STATUS_LABELS, TERMINAL_STATUSES, useWorkforceStore, isAllTasksScope } from '../../stores/workforce'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from '../fetchState'
import FetchNotice from '../FetchNotice'
import { useNavigationStore } from '../../stores/navigation'
import { CANVAS_TAB_VIEWS } from '../../views'
import type { TaskActionItem, TaskEventItem, TaskStatus } from '../../api/tasks'

/**
 * ⭐ 页签值取自 views.ts::CANVAS_TAB_VIEWS —— 深链 view id 与页签 value
 *   **同源**。两处各写一份字面量, 页签一改名深链就静默失效
 *   (表现: 跳过去了但页签没激活)。
 */
type OrchestrationTab = 'canvas' | 'audit' | typeof CANVAS_TAB_VIEWS.orchestration

interface Props {
  /**
   * ⭐ 初始页签 (2026-10-29 双模块 IA 重塑)。
   *   `tasks` 这个 view id 是**深链**: 画布仍渲染编排页, 只是激活任务台页签
   *   (SPEC §3.6: "改为跳编排页并激活 tasks 页签")。
   */
  initialTab?: OrchestrationTab
}

export default function OrchestrationPage({ initialTab = 'canvas' }: Props) {
  const [tab, setTab] = useState<OrchestrationTab>(initialTab)

  // ⭐⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-04): 节点数必须说清**真节点**与**入口标记**。
  //   画布上画着 22 个节点, 但其中 2 个是 `__start__` / `__end__` **入口标记**
  //   ⇒ 「真实 22 节点快照」是在说一件不成立的事 (真节点只有 20 个)。
  //   ⇒ 现在: 真节点 = 拓扑里 type !== 'entry' 的; 入口标记 = 剩下的那些。
  //   ⚠️ 两个数都**实时算**, 任何一个写死都会让界面与画布对不上。
  const dagRealNodeCount = DAG_NODES.filter((n) => n.type !== 'entry').length
  const dagEntryMarkerCount = DAG_NODES.length - dagRealNodeCount
  const dagEmployeeCount = DAG_NODES.filter((n) => n.type === 'employee').length
  const taskStatusCount = Object.keys(STATUS_LABELS).length

  return (
    <div className="orch-block">
      <div className="orch-block-ai orch-block-ai--d-flex-ai-center-g-space-3-pb-space-3-fs2-0">
        <Segmented
          value={tab}
          onChange={(v) => setTab(v as OrchestrationTab)}
          options={[
            { value: 'canvas', label: '编排画布' },
            { value: 'audit', label: 'ActionBus 审计流水' },
            { value: CANVAS_TAB_VIEWS.orchestration, label: '任务台' },
          ]}
        />
        {/* ⭐⭐ 2026-11-19 批次 UX-v4 (设计 P1-11): **工具条只剩控件**。
            说明文案此前与页签并排放在工具条里 ⇒ 工具条变成"标题条",
            而这些字讲的是**下面那块内容**是什么 ⇒ 归位到内容区顶部。 */}
      </div>

      {/* 说明文案移进内容区: 它讲的是**下面这块**是什么, 不该占着工具条 */}
      <div className="orch-text orch-text--fs-xs-c-muted orch-block-ai-2--pb-space-2" data-testid="orch-description">
        {/* ⭐⭐ 2026-10-31 批次 8-U: 这行字里的三个数此前是**写死**的
            (「真实 22 节点快照 … 7 岗位」/「任务 9 态状态机」) ——
            拓扑或状态机一改, 界面就在说一件**已经不成立**的事。
            ⇒ 三个数都改成**实时算**: 真节点数 = 拓扑里 type!=='entry' 的节点数,
              入口标记数 = 拓扑里剩下的那些(UX-v4: 说清 22 里有 2 个不是真节点),
              岗位数 = 拓扑里 type==='employee' 的节点数,
              态数 = 状态标签表的条目数(与后端状态机同一份取值)。 */}
        {tab === 'canvas' &&
          `Supervisor 多智能体编排拓扑 · 真实 ${dagRealNodeCount} 节点快照（画布另含 ${dagEntryMarkerCount} 个入口标记） · ${dagEmployeeCount} 岗位`}
        {tab === 'audit' && '所有副作用的唯一收口点: 幂等键 sha256(task|step|tool|args) · 四档风险 · 双闸'}
        {tab === CANVAS_TAB_VIEWS.orchestration &&
          `任务 ${taskStatusCount} 态状态机 · 审批是独立资源`}
      </div>

      <div className="orch-block-fx orch-block-fx--fx-1-mh-0">
        {tab === 'canvas' && <DagCanvas />}
        {tab === 'audit' && <ActionBusAuditPanel />}
        {tab === CANVAS_TAB_VIEWS.orchestration && <WorkforceView initialTab="tasks" />}
      </div>
    </div>
  )
}

/**
 * ActionBus 审计流水: 选中最近的活跃任务, 展示它的动作账本 (真实)。
 * ⭐ 高风险行 (EXTERNAL/DESTRUCTIVE) 风险色左边条高亮;
 *   PENDING_APPROVAL 的动作给「去审批」入口 (审批单由总线自动创建,
 *   这里不做第二套提交路径 —— 审批中心才是定案入口)。
 */
function ActionBusAuditPanel() {
  const tasks = useWorkforceStore((s) => s.tasks)
  const loadingTasks = useWorkforceStore((s) => s.loadingTasks)
  const tasksError = useWorkforceStore((s) => s.tasksError)
  const tasksScope = useWorkforceStore((s) => s.tasksScope)
  const detailError = useWorkforceStore((s) => s.detailError)
  const loadingTaskDetail = useWorkforceStore((s) => s.loadingTaskDetail)
  const loadTasks = useWorkforceStore((s) => s.loadTasks)
  const selectedTaskId = useWorkforceStore((s) => s.selectedTaskId)
  const selectedActions = useWorkforceStore((s) => s.selectedActions)
  const selectedEvents = useWorkforceStore((s) => s.selectedEvents)
  const selectTask = useWorkforceStore((s) => s.selectTask)
  const jumpToView = useNavigationStore((s) => s.jumpToView)

  useEffect(() => {
    void loadTasks()
  }, [loadTasks])

  // 默认选中最近的非终态任务 (没有活跃的就取第一行 —— 空态由 selectTask 兜)
  const activeTaskId = useMemo(() => {
    if (selectedTaskId) return selectedTaskId
    const active = tasks.find((t) => !TERMINAL_STATUSES.includes(t.status))
    return active?.task_id ?? tasks[0]?.task_id ?? null
  }, [selectedTaskId, tasks])

  useEffect(() => {
    if (activeTaskId && activeTaskId !== selectedTaskId) void selectTask(activeTaskId)
  }, [activeTaskId, selectedTaskId, selectTask])

  // ⭐⭐ 批次 8-T: 「任务列表是空的」与「任务列表取不到」是两件事。
  //   以前这里只判 `tasks.length === 0 && !loadingTasks` ⇒ 请求挂了也显示
  //   「还没有任务 —— 在任务台建一个任务」⇒ 用户以为系统里一个任务都没有。
  //   而这一页本身就是「谁做了什么」的真相页, 最不该说谎。
  //   ⚠️ 任务槽位是**共享**的 ⇒ 只认**全量作用域**的失败 (工作台的失败不归我)。
  const tasksErrorIsMine = isAllTasksScope(tasksScope) ? tasksError : null
  const phase = fetchPhase({
    loading: loadingTasks,
    error: tasksErrorIsMine,
    count: tasks.length,
  })
  // ⭐ 批次 8-T: 动作明细取不到 ⇒ 不能显示成"没有动作"。
  // ⭐⭐⭐ 8-X: loading 必须是**明细自己的**在飞标志 —— 以前传的是
  //   `loadingTasks`(任务列表的), 动作明细在飞时它是 false ⇒ 相位落到
  //   empty ⇒ 界面在还没取到的时候断言「这个任务还没有执行任何动作。」
  //   ⇒ 而这一页是「谁做了什么」的真相页, 最不该说谎。
  const actionPhase = fetchPhase({
    loading: loadingTaskDetail,
    error: detailError,
    count: selectedActions.length,
  })

  if (phase === 'error') {
    return (
      <div className="orch-block-ai-2 orch-block-ai-2--d-flex-ai-center-jc-center-h-full">
        <FetchNotice phase={phase} error={tasksErrorIsMine} onRetry={() => void loadTasks()} />
      </div>
    )
  }

  if (phase === 'empty') {
    return (
      <div className="orch-block-ai-2 orch-block-ai-2--d-flex-ai-center-jc-center-h-full">
        <PageEmpty size="panel" description="还没有任务 —— 在任务台建一个任务, 动作流水会落在这里" />
      </div>
    )
  }

  const columns = [
    {
      title: '#',
      dataIndex: 'step_index',
      width: 44,
      render: (v: number) => <span className="stat-number stat-number--fs-12" >{v}</span>,
    },
    {
      title: '工具',
      dataIndex: 'tool_name',
      render: (v: string, row: TaskActionItem) => (
        <span className="orch-text-ff orch-text-ff--ff-font-mono-fs-12">
          {row.server_id ? `${row.server_id} · ` : ''}{v}
        </span>
      ),
    },
    {
      title: '风险档',
      dataIndex: 'risk_level',
      width: 110,
      render: (v: string) => (
        <SemanticTag tone={riskTone(v)}>
          {RISK_LABELS[v]?.text ?? v}
        </SemanticTag>
      ),
    },
    {
      title: '结局',
      dataIndex: 'status',
      width: 120,
      // ⭐ 原始英文枚举(EXECUTED / PENDING_APPROVAL / …) → 中文
      //   (2026-10-30 批次 8-N)。同表「风险档」列已经是中文 ⇒ 同表两个口径。
      render: (v: string) => (
        <SemanticTag tone={actionTone(v)}>{ACTION_LABELS[v] ?? v}</SemanticTag>
      ),
    },
    {
      title: '幂等键 (idempotency_key)',
      dataIndex: 'idempotency_key',
      ellipsis: true,
      render: (v: string) => (
        <Tooltip title={v}>
          <span className="orch-text-ff-2 orch-text-ff-2--ff-font-mono-fs-11-c-muted">
            {v ? `${v.slice(0, 18)}…` : '-'}
          </span>
        </Tooltip>
      ),
    },
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 150,
      render: (v: string) => (
        <span className="orch-text-ff-2 orch-text-ff-2--ff-font-mono-fs-11-c-muted">
          {v?.replace('T', ' ').slice(0, 19) ?? '-'}
        </span>
      ),
    },
    {
      title: '',
      key: 'approve',
      width: 110,
      render: (_: unknown, row: TaskActionItem) =>
        row.status === 'PENDING_APPROVAL' ? (
          <Button size="small" icon={<AuditOutlined />} onClick={() => jumpToView('approvals')} data-testid={`audit-approve-${row.id}`}>
            去审批
          </Button>
        ) : null,
    },
  ]

  const highRisk = (row: TaskActionItem) => row.risk_level === 'EXTERNAL' || row.risk_level === 'DESTRUCTIVE'
  const pendingCount = selectedActions.filter((a) => a.status === 'PENDING_APPROVAL').length

  return (
    <div className="orch-block-g orch-block-g--d-flex-g-space-4-h-full-mh-0">
      {/* 左: 动作账本表格 */}
      <div
        className="orch-block-fx-2 orch-block-fx-2--fx-1-mw-0-d-flex-fd-col-bg-bg-canvas-bd-1px-soli-17cm1n"
      >
        <div
          className="orch-block-ai-3 orch-block-ai-3--d-flex-ai-center-g-10-p-8px-12px-bdb-1px-solid-v-t8wixc"
        >
          <span className="orch-text-fs orch-text-fs--fs-sm-fw-600">
            task_actions · {activeTaskId ? activeTaskId.slice(0, 12) : '-'}
          </span>
          {pendingCount > 0 && (
            <SemanticTag tone="var(--risk-review-text)">待审批 {pendingCount}</SemanticTag>
          )}
          <span className="orch-box orch-box--ml-auto">
            <Button size="small" icon={<ReloadOutlined />} onClick={() => activeTaskId && void selectTask(activeTaskId)}>
              刷新
            </Button>
          </span>
        </div>
        <div className="orch-block-fx-3 orch-block-fx-3--fx-1-mh-0-ov-auto-p-0-4px">
          <Table
            size="small"
            rowKey="id"
            columns={columns}
            dataSource={selectedActions}
            pagination={false}
            loading={loadingTaskDetail}
            rowClassName={(row) => (highRisk(row) ? 'audit-row-highrisk' : '')}
            // ⭐ 批次 8-T: 动作明细取不到时不能显示成"没有动作" ——
            //   这一页是「谁做了什么」的真相页, 最不该说谎。
            locale={{
              emptyText: (
                <FetchNotice
                  phase={actionPhase}
                  error={detailError}
                  emptyText="这个任务还没有执行任何动作。"
                />
              ),
            }}
          />
        </div>
      </div>

      {/* 右: 事件时间线 (append-only 审计) — 代码风格日志视图 */}
      <div className="orch-block-w orch-block-w--w-340-fs2-0-d-flex-fd-col-g-space-2">
        <CodePane
          title="task_events · append-only"
          maxHeight={undefined as unknown as number}
          style={{ flex: 1, minHeight: 0 }}
          lines={eventLines(selectedEvents)}
        />
      </div>
    </div>
  )
}

/** 事件流水的日志行 (状态迁移 + actor/reason)。 */
function eventLines(events: TaskEventItem[]): React.ReactNode[] {
  if (events.length === 0) return ['(暂无事件)']
  return events.map((e) => {
    const ts = e.created_at?.replace('T', ' ').slice(11, 19) ?? '--:--:--'
    // ⭐⭐ 2026-10-31 批次 8-Q: 状态必须**走标签表**, 不许直接插值原始枚举。
    //   背景: 同一份 task_events, 任务台(WorkforceView)与员工工作台(EmployeeWorkspace)
    //   都用 STATUS_LABELS, 只有编排页这一处摊的是裸英文(PLANNED → RUNNING) ——
    //   8-O 修了这里的 **actor**(人名), 漏了 **status**(枚举), 而当时的守卫
    //   判据只是"这个组件被某个测试 import 过" ⇒ 结构上就抓不到它。
    //   ⚠️ 写法与另两个渲染点**逐字同款**(内联查表): 守卫要能机械判定
    //     "这一处查表覆盖的是哪个字段", 抽成局部函数反而判不准。
    //   ⚠️ 回落成原始值是允许的(那至少是真的), 但**必须先查表**。
    const move =
      e.from_status && e.to_status
        ? `${STATUS_LABELS[e.from_status as TaskStatus] ?? e.from_status} → ${
            STATUS_LABELS[e.to_status as TaskStatus] ?? e.to_status
          }`
        : STATUS_LABELS[e.to_status as TaskStatus] ?? e.to_status
    // ⭐ 操作者显示**人名**(2026-10-30 批次 8-N): actor 的形态有 user:<id> /
    //   employee:<id> / system / queue 四种, 直接摆出来等于把内部标识摊给读者。
    //   解析不出来时回落到原始值(那至少是真的)。
    const meta = [e.actor_name ?? e.actor, e.reason].filter(Boolean).join(' · ')
    return `${ts}  ${move}${meta ? `  ${meta}` : ''}`
  })
}
