/**
 * ============================================================
 * EmployeeWorkspace.tsx — 员工工作台
 * ============================================================
 *
 * 员工是一等对象, 所以他的工作台不是"某个视图的一个 tab", 而是
 * 有自己路由 (view='workspace' + activeEmployeeId) 的一级页面。
 *
 * 三个 tab 的分工 (刻意不重叠):
 *   对话 —— 与这个员工的对话流 (问答)
 *   任务 —— 他名下的任务; 选中一个看它的动作账本 + 状态流转时间线
 *   账本 —— 跨任务的动作流水 (他到底动过什么), 按任务分组
 * 任务 tab 的账本是"这个任务做了什么", 账本 tab 是"这个人做过什么"。
 */

import { useEffect, useMemo, useState } from 'react'
import {
  Table,
  Card,
  Descriptions,
  Timeline,
  Spin,
  Tabs,
  Button,
  Space,
  Form,
  Input,
  Select,
  Modal,
  Tooltip,
  Tag,
  message,
} from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import { EmployeeAvatar } from './EmployeeAvatar'
import EmployeeStatusChip from './EmployeeStatusChip'
import DemoBadge, { splitDemoSuffix } from './DemoBadge'
import ChatWindow from './ChatWindow'
import PageEmpty from './PageEmpty'
// ⭐⭐ 「计划步骤」卡是**共享组件**（与任务台同一份 ⇒ 同一套列名）。
import PlanStepsCard from './PlanStepsCard'
import {
  useWorkforceStore,
  STATUS_LABELS,
  RISK_LABELS,
  ACTION_LABELS,
  TERMINAL_STATUSES,
} from '../stores/workforce'
import { getTaskActions, type TaskStatus, type EmployeeItem, type TaskActionItem, type TaskItem } from '../api/tasks'
// 403 与其它错误必须能分开: "你没权限" 与 "服务端挂了" 是两句话 (8-O 的规矩)。
import { isForbiddenError } from '../api/client'
// 权限码 (后端 app/rbac.py 同一套)。判据按**权限码**而不是角色名 ——
// 自定义角色的形态是 role id, 按角色名判一个能力都判不出来 (批次 8-O 的规矩)。
import { useAuthStore } from '../stores/auth'
// ⭐ 自定义工作流（工作流模式）—— 与任务台同一口径。
import { useWorkflowsStore } from '../stores/workflows'
// 语义色唯一出处 (employeesTokens 只保留 canvas 场景的 cssToken/CHART_ACCENT)
import { RISK_TONES, statusTone } from '../theme/semantic'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase, FETCH_NOTICE, countLabel, type FetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import { cssVars } from '../theme/cssVars'
import DegradedBadge, { DegradationList } from './DegradedBadge'

export default function EmployeeWorkspace({ employee }: { employee: EmployeeItem }) {
  const store = useWorkforceStore()
  const workflowStore = useWorkflowsStore()
  const [tab, setTab] = useState('chat')
  const [newOpen, setNewOpen] = useState(false)
  const [form] = Form.useForm()

  // ⭐ 可选的工作流（只列**启用中**的 —— 停用的不该被新任务选中）
  const activeWorkflows = workflowStore.workflows.filter((w) => w.active)

  // ⚠️ 只在打开「交办任务」弹窗时取工作流列表 —— 平时不白取。
  useEffect(() => {
    if (!newOpen) return
    void workflowStore.load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newOpen])

  useEffect(() => {
    void store.loadTasks({ employee_id: employee.employee_id })
    void store.loadRoster()
  }, [employee.employee_id])

  const myTasks = useMemo(
    () => store.tasks.filter((t) => t.employee_id === employee.employee_id),
    [store.tasks, employee.employee_id]
  )

  // ⭐⭐ 计数必须**同源**: store.tasks 是共享槽位, 任务台(全量)与
  //   工作台(按员工)写同一个槽位 ⇒ total 可能属于**另一个集合**。
  //   ⇒ 只有 scope 正好是"这个员工"时才用那个数, 否则显示"—"
  //   (意思是"还没取到", 而不是显示一个不属于这个集合的数)。
  const scope = useWorkforceStore((s) => s.tasksScope)
  const scopeMatches = scope?.employee_id === employee.employee_id
  const myTaskTotal = scopeMatches ? store.tasksTotal : null
  const myActiveTotal = scopeMatches ? store.tasksActiveTotal : null
  // ⭐⭐ 批次 8-T: 失败态必须**分域 + 认作用域** ——
  //   tasksError 落在共享槽位上, 只有当失败的那个 scope 正是"这个员工"
  //   时才归我 (loadTasks 失败时也会记 scope, 见 store)。
  //   ⇒ 以前这里只看 myTasks.length, 请求挂了也显示「还没有交办过任务。」
  //   还附一句「点右上角交办任务派第一个活给他」⇒ 用户以为员工是闲的,
  //   于是**再派一单** —— 而真相是列表根本没加载出来。
  const myTaskError = scopeMatches ? store.tasksError : null
  const taskPhase = fetchPhase({
    loading: store.loadingTasks,
    error: myTaskError,
    count: myTasks.length,
  })

  /**
   * ⭐ 建任务 = task:create (后端 POST /api/tasks 的硬门, app/api/tasks.py)。
   *   没有这个码的用户点了必然 403 ⇒ 别给他一个注定失败的按钮 ——
   *   任务台的「新建任务」早就这么做了 (WorkforceView.tsx), 这里是对齐它。
   *   判据按**权限码**而不是角色名, 与后端 app/api/deps.py 同一口径。
   */
  const userPermissions = useAuthStore((s) => s.user?.permissions)
  const canCreateTask = !!userPermissions?.includes('task:create')

  const caps = employee.capabilities ?? []

  // 工作态判定: 名册快照(status)或本人任务列表里还有非终态任务都算"工作中"。
  // ⭐ 任务列表比名册快照实时 —— 刚派出去的任务立刻反映, 不用等 30s 轮询。
  const workingNow =
    employee.status === 'busy' ||
    myTasks.some((t) => !TERMINAL_STATUSES.includes(t.status))

  return (
    <div className="employees-workspace-page">
      {/* ---------- 员工头部 ---------- */}
      <header
        className="employees-workspace-section"
      >
        <EmployeeAvatar
          employeeId={employee.avatar || employee.employee_id}
          size={64}
          status={employee.status}
          title={employee.display_name}
        />
        <div className="employees-workspace-header-body">
          <div className="employees-workspace-header">
            <h1
              className="employees-workspace-heading"
            >
              {employee.display_name}
            </h1>
            <span className="employees-workspace-title">
              {employee.title}
            </span>
            <EmployeeStatusChip status={employee.status} working={workingNow} />
          </div>
          <div
            className="employees-workspace-subtitle"
          >
            {employee.description || '职责尚未在名册中声明。'}
          </div>

          {/* ⭐⭐ 2026-11-19 批次 UX-v4 (设计 P1-7): 能力 chip 移到**姓名下方第二行**。
              此前 chip 在头部块的**最右端** ⇒ chip 与姓名的水平距离实测 ~1100px
              ⇒ 用户读"这位同事叫什么"要横跨整个屏幕才能找到他的能力。
              ⇒ 现在 chip 紧跟在姓名/职责下方 ⇒ 视线不用横跳。 */}
          <div className="ws-caps-row" data-testid="ws-capability-row">
            {caps.length === 0 ? (
              <Tooltip title="该员工没有绑定任何 MCP server，只使用共享知识库检索。">
                <Tag
                  className="fe-tag-plain"
                >
                  仅共享知识库
                </Tag>
              </Tooltip>
            ) : (
              caps.map((c) => {
                /* ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P0-11): 与名册页**同一条**纪律 ——
                   演示档标记走 DemoBadge, chip 文字色**统一中性**。
                   (此前这里是 "(demo)" 内联文本 + 按 risk 档染色 ⇒ 与名册页
                   一模一样的缺陷, 两处却长得不一样。) */
                const { label, isDemo } = splitDemoSuffix(c.name)
                return (
                  <Tooltip key={c.server_id} title={`风险档：${RISK_LABELS[c.risk]?.text ?? c.risk}（server 级）`}>
                    <Tag
                      className="fe-tag-plain-2"
                    >
                      {label}
                      {isDemo && (
                        <DemoBadge title="演示档：该能力为演示数据，未接真实业务系统" />
                      )}
                    </Tag>
                  </Tooltip>
                )
              })
            )}
          </div>
        </div>
      </header>

      {/* ---------- 三个 tab ---------- */}
      <div className="employees-workspace-tabs">
        <Tabs
          activeKey={tab}
          onChange={setTab}
          // ⭐ workspace-tabs 的 flex 链写在 tokens.css(见那里的注释):
          //   Tabs 自身要 flex 列 + 内容区 flex:1, 否则"对话" tab 里
          //   ChatWindow 的 height:100% 找不到确定的父高度, 输入框又会
          //   退回"贴在消息下方浮着"。滚动交给内容区, 三个 tab 共用。
          className="workspace-tabs fe-tabs-pad"
          /* F1: 水平留白走 --page-padding(32), 与 workforce/obs/orch/admin 的
             页签起点同一条线; 顶部留白由上方头部块承担。 */
          items={[
            {
              key: 'chat',
              label: '对话',
              children: (
                // ⚠️ 不写 calc(100vh - NNNpx): 那个 N 是头部 + Tabs 高度的手工缝合,
                //   任何一处改尺寸就会慢慢漂移。让 flex 自己分配。
                <div
                  className="employees-workspace-dialog-body"
                >
                  <div className="employees-workspace-dialog">
                    {/* ⭐ employeeId 是这个对话框存在的理由。不传的话后端
                        不知道在跟谁说话, 会退回通用知识助手 —— 用户点开
                        「财务专员」问"你能干什么", 收到的却是
                        "我是企业内部知识库助手"。 */} 
                    <ChatWindow employeeId={employee.employee_id} />
                  </div>
                </div>
              ),
            },
            {
              key: 'tasks',
              // ⭐ 徽标数用**后端给的总数** (2026-10-30 批次 8-L),
              //   不用 myTasks.length —— 那是"这一页有几条", 超过 limit 时封顶。
              // ⭐⭐⭐ 批次 8-AB: 计数有**三态**, 不能只判"有没有数":
              //   store 失败时把 total **清零**却仍记着 scope ⇒ myTaskTotal = 0
              //   ⇒ 旧写法 `myTaskTotal ?? '—'` 显示「任务 (0)」,
              //   而**同一块面板**的正文正在说「取不到这份数据」
              //   ⇒ 同一屏两句话互相打架 ⇒ 用户读成"这个员工没有任务"
              //   ⇒ 于是**再派一单**(正是 8-T 要消灭的后果 —— 8-T 修了正文, 漏了页签)。
              //   ⇒ 现在统一走共享判定 countLabel(): 取不到 ⇒ '?'; 还没取到 ⇒ '—'; 真值 ⇒ N。
              label: `任务 (${countLabel({ count: myTaskTotal, phase: taskPhase })})`,
              children: (
                <div className="employees-workspace-task-column">
                  <div className="employees-workspace-section-head">
                    <span className="employees-workspace-section-hint">
                      {taskPhase === 'error'
                        ? FETCH_NOTICE.error.title
                        : myTaskTotal === null
                        ? '正在取这个员工的任务…'
                        : myTaskTotal === 0
                        ? '还没有交办过任务。'
                        : // ⭐ N 与 M 同源 (都来自后端同一响应) ⇒ 互相验算对得上
                        `共 ${myTaskTotal} 个任务，其中 ${myActiveTotal ?? 0} 个进行中。`}
                    </span>
                    {/* ⚠️ 只有 task:create 权限的用户才看得到这个入口 ——
                        没有权限的用户点它只会拿到一个 403 (后端 POST /api/tasks
                        的硬门)。权限仍由后端把关, 这里只是别给注定失败的按钮
                        —— 与任务台的「新建任务」同一款判据 (WorkforceView.tsx)。 */}
                    {canCreateTask && (
                      <Button
                        size="small"
                        icon={<PlusOutlined />}
                        onClick={() => setNewOpen(true)}
                      >
                        交办任务
                      </Button>
                    )}
                  </div>
                  {/* ⭐ 失败态**不渲染**任务表 —— 否则表里是空的, 而空表会被
                      读成"这个员工没有任务"。失败时该显示的是「取不到」。 */}
                  {taskPhase === 'error' ? (
                    <FetchNotice
                      phase={taskPhase}
                      error={myTaskError}
                      onRetry={() => void store.loadTasks({ employee_id: employee.employee_id })}
                    />
                  ) : (
                    <TaskBoard tasks={myTasks} canCreateTask={canCreateTask} phase={taskPhase} />
                  )}
                </div>
              ),
            },
            {
              key: 'ledger',
              label: '动作账本',
              children: <ActionLedger tasks={myTasks} phase={taskPhase} />,
            },
          ]}
        />
      </div>

      <Modal
        title={`交办任务给 ${employee.display_name}`}
        open={newOpen}
        onCancel={() => setNewOpen(false)}
        okText="创建"
        cancelText="取消"
        onOk={async () => {
          // ⚠️ 表单校验失败**也会 reject** —— 但它带 errorFields, 不是接口错误。
          //   那种情况 antd 已经在字段上标红了, 再弹一个 toast 就是双重报错,
          //   而且会把"你没填完"说成"系统出错了"。
          try {
            const v = await form.validateFields()
            // ⭐ 重载**按这个员工**的集合 —— 无 filter 的刷新会把工作台的
            //   「按员工」口径冲掉: 徽标退化成「—」, 提示文案谎称"正在取"。
            await store.createTask(
              {
                title: v.title,
                employee_id: employee.employee_id,
                goal: v.goal ?? '',
                acceptance_criteria: v.acceptance_criteria ?? '',
                // ⭐ 工作流模式（可选）—— 不传就是自动计划。
                workflow_id: v.workflow_id || undefined,
              },
              { employee_id: employee.employee_id },
            )
            setNewOpen(false)
            form.resetFields()
            message.success(`已交办给 ${employee.display_name}`)
          } catch (e: any) {
            if (e?.errorFields) return // 表单没填对: 字段上已经标红了
            message.error(
              isForbiddenError(e)
                ? '你没有创建任务的权限'
                : `交办失败: ${e?.message ?? e}`,
            )
          }
        }}
      >
        <Form form={form} layout="vertical" className="fe-form-gap">
          <Form.Item name="title" label="任务标题" rules={[{ required: true, message: '请填写任务标题' }]}>
            <Input placeholder="例如：整理本周工单超时原因" />
          </Form.Item>
          {/* ⭐ 自定义工作流（可选）—— 与任务台的「新建任务」同一口径:
              选了它, 任务就按这套步骤跑（后端跳过初始化器）。 */}
          <Form.Item name="workflow_id" label="工作流（可选）">
            <Select
              allowClear
              placeholder="不指定 —— 由模型自动拆步骤"
              options={activeWorkflows.map((w) => ({
                value: w.workflow_id,
                label: `${w.name}（${w.steps?.length ?? 0} 步）`,
              }))}
            />
          </Form.Item>
          <Form.Item name="goal" label="目标">
            <Input.TextArea rows={3} placeholder="希望这个员工达成什么" />
          </Form.Item>
          <Form.Item name="acceptance_criteria" label="验收标准">
            <Input.TextArea rows={2} placeholder="怎样算做完" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}

/** 任务列表 + 选中任务的动作账本与状态流转 */
function TaskBoard({
  tasks,
  canCreateTask,
  phase,
}: {
  tasks: ReturnType<typeof useWorkforceStore.getState>['tasks']
  canCreateTask: boolean
  /** ⭐ 共享判定给出的相位 (批次 8-T): 只有 'empty' 才是"真的没有"。 */
  phase: FetchPhase
}) {
  const store = useWorkforceStore()
  const selected = tasks.find((t) => t.task_id === store.selectedTaskId)

  // ⭐ 批次 8-T: 动作明细取不到 ⇒ 「这个任务还没有执行任何动作」是假的
  //   (selectTask 失败时 selectedActions 为空, 而那是"没取到"不是"没有")。
  // ⭐⭐⭐ 8-X: 明细失败读 **detailError**(与"执行失败"分家 —— 共用一个槽位时,
  //   上一个任务的失败会顶着**这个**任务的面板显示); 且**还在取**时是 loading
  //   而不是 empty ⇒ 界面不会在还没取到的时候断言「没有执行任何动作」。
  const actionError = store.detailError
  const actionPhase = fetchPhase({
    loading: store.loadingTaskDetail,
    error: actionError,
    count: store.selectedActions.length,
  })

  if (phase === 'empty') {
    return (
      <PageEmpty
        description={
          <span className="employees-workspace-empty-text">
            还没有交办过任务。
            {/* ⚠️ 没有 task:create 时**不许**提到那个按钮 ——
                空态文案指向一个用户根本点不到的东西, 就是在许诺做不到的事
                (批次 8-P 立的那条规矩)。 */}
            {canCreateTask && (
              <>
                <br />
                点右上角「交办任务」派第一个活给他 —— 派单是员工系统里最高频的动作。
              </>
            )}
          </span>
        }
      />
    )
  }

  return (
    <div className="employees-workspace-columns">
      <div className="employees-workspace-table-cell">
        <Table
          rowKey="task_id"
          dataSource={tasks}
          size="small"
          pagination={false}
          loading={store.loadingTasks}
          // ⭐ 批次 8-T: 加载中且还没有数据时这张表会渲染成空表 ——
          //   不接管它的空态就会落回 antd 默认的「暂无数据」(一句关于现实的断言)。
          locale={{
            emptyText: (
              <FetchNotice
                phase={phase}
                error={store.tasksError}
                emptyText="还没有交办过任务。"
              />
            ),
          }}
          onRow={(record) => ({
            onClick: () => void store.selectTask(record.task_id),
            style: {
              cursor: 'pointer',
              background:
                store.selectedTaskId === record.task_id ? 'var(--bg-hover)' : 'transparent',
            },
          })}
          rowClassName="doc-table-row"
          columns={[
            {
              title: '任务',
              dataIndex: 'title',
              render: (t: string) => (
                <span className="employees-workspace-task-title">
                  {t}
                </span>
              ),
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 88,
              // ⭐ 2026-12-04 P1: 同一批任务的降级标记必须与任务台**同一个口径**
              //   ⇒ 判定与渲染都走 DegradedBadge(共享), 不在这里另写一份。
              render: (s: TaskStatus, t: TaskItem) => (
                <span className="employees-workspace-status fe-color" style={cssVars({ '--fe-color': statusTone(s) })}>
                  {STATUS_LABELS[s] ?? s}
                  <DegradedBadge task={t} />
                </span>
              ),
            },
          ]}
        />
      </div>

      <div className="employees-workspace-table-cell">
        {!selected ? (
          <PageEmpty
            size="panel"
            description={<span className="employees-workspace-empty-note">左侧选一个任务，看它的动作账本与状态流转</span>}
          />
        ) : (
          <Space direction="vertical" size={16} className="fe-control-full">
            <Card size="small" styles={{ body: { padding: 16 } }}>
              <Descriptions
                size="small"
                column={1}
                colon={false}
                items={[
                  { key: 'title', label: '任务', children: selected.title },
                  { key: 'goal', label: '目标', children: selected.goal || '—' },
                  {
                    key: 'ac',
                    label: '验收',
                    children: selected.acceptance_criteria || '—',
                  },
                ]}
              />
              {/* ⭐ 2026-12-04 P1: 与任务台详情同一个共享组件 ⇒ 同一口径。 */}
              <DegradationList task={selected} />
            </Card>

            {/* ⭐⭐⭐ 「计划步骤」卡 —— 与**任务台同一份组件**
                （components/PlanStepsCard.tsx）⇒ 两处界面看到同一套列名。
                为什么员工侧也要画: 工作流模式下「这一步要做什么」是**用户写的**,
                员工执行时正需要它（计划不是模型现编的, 但**界面必须看得见**）。
                ⚠️ 列名纪律: 本屏的任务表有一列叫「状态」, 动作账本有一列叫「结果」
                ⇒ 卡片用「执行情况」/「小结」区分（见 PlanStepsCard 的注释）。 */}
            <PlanStepsCard planJson={selected.plan_json} />

            <Card size="small" title="动作账本" styles={{ body: { padding: 0 } }}>
              <Table
                rowKey="id"
                dataSource={store.selectedActions}
                size="small"
                pagination={false}
                locale={{
                  // ⭐ 批次 8-T: 「这个任务还没有执行任何动作」是一句**关于现实的断言** ——
                  //   动作明细取不到时它是假的 ⇒ 空态必须能区分。
                  emptyText: (
                    <FetchNotice
                      phase={actionPhase}
                      error={actionError}
                      emptyText="这个任务还没有执行任何动作。"
                    />
                  ),
                }}
                columns={[
                  { title: '#', dataIndex: 'step_index', width: 40 },
                  {
                    title: '工具',
                    dataIndex: 'tool_name',
                    render: (t: string) => (
                      <code className="employees-workspace-tool-name">{t}</code>
                    ),
                  },
                  {
                    title: '风险',
                    dataIndex: 'risk_level',
                    width: 76,
                    render: (r: string) => (
                      <span className="employees-workspace-status fe-color" style={cssVars({ '--fe-color': RISK_TONES[r] ?? 'var(--text-tertiary)' })}>
                        {RISK_LABELS[r]?.text ?? r}
                      </span>
                    ),
                  },
                  {
                    title: '结果',
                    dataIndex: 'status',
                    width: 96,
                    // ⭐ 原始英文枚举 → 中文(2026-10-30 批次 8-N)。
                    //   同表"风险"列已经是中文, 结果列摆英文 ⇒ 同表两个口径。
                    render: (s: string) => (
                      <span className="employees-workspace-action-label">
                        {ACTION_LABELS[s] ?? s}
                      </span>
                    ),
                  },
                ]}
              />
            </Card>

            <Card size="small" title="状态流转" styles={{ body: { padding: '16px 16px 0' } }}>
              <Timeline
                items={store.selectedEvents.map((ev) => ({
                  color: statusTone(ev.to_status as TaskStatus),
                  children: (
                    <span className="employees-workspace-transition-status">
                      {STATUS_LABELS[ev.to_status as TaskStatus] ?? ev.to_status}
                      {ev.actor && (
                        // ⭐ 操作者显示**人名**(2026-10-30 批次 8-N):
                        //   actor 的形态有 user:<id> / employee:<id> / system /
                        //   queue 四种, 直接摆出来等于把内部标识摊给读者。
                        //   解析不出来时回落到原始值(那至少是真的)。
                        <span className="employees-workspace-empty-note">
                          {' · '}
                          {ev.actor_name ?? ev.actor}
                        </span>
                      )}
                    </span>
                  ),
                }))}
              />
            </Card>
          </Space>
        )}
      </div>
    </div>
  )
}

/**
 * 跨任务的动作流水: 这个员工动过什么。
 *
 * ⭐ 为什么本地聚合而不用 store.selectedActions:
 *   selectedActions 绑在"当前选中任务"上, 是单任务视图。账本要的是
 *   跨任务的全量流水, 在循环里反复调 selectTask 会让彼此覆盖 ——
 *   最后一行的数据会盖掉前面所有任务, 而界面上看起来每行都"有数据"。
 *   所以这里自己维护 taskId -> actions 的映射。
 */
function ActionLedger({
  tasks,
  phase,
}: {
  tasks: ReturnType<typeof useWorkforceStore.getState>['tasks']
  /** ⭐ 共享判定给出的相位 (批次 8-T): 只有 'empty' 才是"真的没有任务"。 */
  phase: FetchPhase
}) {
  const [actionsByTask, setActionsByTask] = useState<Record<string, TaskActionItem[]>>({})
  const [loading, setLoading] = useState(false)
  const [openTaskId, setOpenTaskId] = useState<string | null>(null)
  // ⭐⭐ 批次 8-T: 单个任务的动作明细取不到时, **不许**把它当成"没有动作"。
  //   以前 catch 里直接 `collected[t.task_id] = []` ⇒ 那个任务显示成"零动作",
  //   而真相是"没取到"。⇒ 记下来, 让界面说「取不到」。
  const [actionError, setActionError] = useState<string | null>(null)
  // ⭐⭐⭐ 批次 8-T 收尾: **按任务**记住哪些任务取不到 ——
  //   只记一个聚合的 actionError 不够: 账本是**逐个任务**展开的,
  //   聚合错误会让"一个任务失败"看起来像"全部失败"。
  const [failedTaskIds, setFailedTaskIds] = useState<string[]>([])

  useEffect(() => {
    let cancelled = false
    if (tasks.length === 0) {
      setActionsByTask({})
      setFailedTaskIds([])
      return
    }
    setLoading(true)
    void (async () => {
      // 任务数在 demo 场景是个位数, 串行拉避免打爆并发
      const collected: Record<string, TaskActionItem[]> = {}
      const failedIds: string[] = []
      let failed = 0
      for (const t of tasks) {
        try {
          collected[t.task_id] = await getTaskActions(t.task_id)
        } catch {
          // 单个任务失败不该让整个账本空掉 —— 但**必须记下来**:
          // 记不下来, 那个任务就会显示成"零动作"(批次 8-T)。
          failed += 1
          failedIds.push(t.task_id)
          collected[t.task_id] = []
        }
        if (cancelled) return
      }
      if (!cancelled) {
        setActionsByTask(collected)
        setFailedTaskIds(failedIds)
        setActionError(failed > 0 ? `${failed} 个任务的动作明细取不到` : null)
      }
    })().finally(() => {
      if (!cancelled) setLoading(false)
    })
    return () => {
      cancelled = true
    }
  }, [tasks])

  // ⭐ 批次 8-T: 动作明细整体取不到 ⇒ 不能显示成"没有动作"。
  const actionCount = Object.values(actionsByTask).reduce((n, a) => n + a.length, 0)
  const actionPhase = fetchPhase({ loading, error: actionError, count: actionCount })

  if (phase === 'empty') {
    return (
      <PageEmpty
        description={
          <span className="employees-workspace-empty-text">
            还没有任何任务，因此没有动作可查。
            <br />
            交办任务后，他每一步工具调用都会记在这里。
          </span>
        }
      />
    )
  }

  return (
    <div className="employees-workspace-actions-column">
      {loading && actionsByTask[tasks[0]?.task_id] === undefined ? (
        <div className="employees-workspace-actions-loading">
          <Spin size="small" />
        </div>
      ) : null}

      {tasks.map((t) => {
        const actions = actionsByTask[t.task_id]
        const expanded = openTaskId === t.task_id
        return (
          <div
            key={t.task_id}
            className="employees-workspace-action-card"
          >
            <button
              type="button"
              onClick={() => setOpenTaskId(expanded ? null : t.task_id)}
              className="employees-workspace-toolbar"
            >
              <span
                className="employees-workspace-action-title"
              >
                {t.title}
              </span>
              <span className="employees-workspace-action-count">
                {actions && actions.length > 0 && (
                  <span className="stat-number employees-workspace-action-steps" >
                    {actions.length} 步
                  </span>
                )}
                <span className="employees-workspace-status fe-color" style={cssVars({ '--fe-color': statusTone(t.status) })}>
                  {STATUS_LABELS[t.status] ?? t.status}
                </span>
              </span>
            </button>

            {expanded && (
              <div className="employees-workspace-action-body">
                {!actions || actions.length === 0 ? (
                  /* ⭐⭐⭐ 批次 8-T 收尾: 这个分支**先于**表格的空态接管了空数组
                     ⇒ 表格 locale 里的 FetchNotice **不可达** ⇒ 动作明细取不到时
                     界面仍然显示「这个任务还没有执行任何动作。」(一句假话)。
                     ⇒ 这里必须**自己判**: 该任务取不到 ⇒ 说「取不到」;
                     真的一个动作都没有 ⇒ 才说「还没有执行任何动作」。 */
                  failedTaskIds.includes(t.task_id) ? (
                    <FetchNotice
                      phase="error"
                      error={
                        failedTaskIds.length > 1
                          ? `这个任务的动作明细取不到（共 ${failedTaskIds.length} 个任务取不到）`
                          : '这个任务的动作明细取不到'
                      }
                      compact
                    />
                  ) : (
                    <span className="employees-workspace-section-hint">
                      这个任务还没有执行任何动作。
                    </span>
                  )
                ) : (
                  <Table
                    rowKey="id"
                    dataSource={actions}
                    size="small"
                    pagination={false}
                    // ⭐ 批次 8-T: 动作明细取不到时不能显示成"没有动作"。
                    locale={{
                      emptyText: (
                        <FetchNotice
                          phase={actionPhase}
                          error={actionError}
                          emptyText="还没有任何动作。"
                        />
                      ),
                    }}
                    columns={[
                      { title: '#', dataIndex: 'step_index', width: 40 },
                      {
                        title: '工具',
                        dataIndex: 'tool_name',
                        render: (tool: string) => (
                          <code className="employees-workspace-tool-name">{tool}</code>
                        ),
                      },
                      {
                        title: '风险',
                        dataIndex: 'risk_level',
                        width: 80,
                        render: (r: string) => (
                          <span className="employees-workspace-status fe-color" style={cssVars({ '--fe-color': RISK_TONES[r] ?? 'var(--text-tertiary)' })}>
                            {RISK_LABELS[r]?.text ?? r}
                          </span>
                        ),
                      },
                      {
                        title: '结果',
                        dataIndex: 'status',
                        width: 110,
                        // ⭐ 原始英文枚举 → 中文(2026-10-30 批次 8-N)。
                        //   同表「风险」列已经是中文, 结果列摆英文 ⇒ 同表两个口径。
                        render: (s: string) => (
                          <span className="employees-workspace-action-label">
                            {ACTION_LABELS[s] ?? s}
                          </span>
                        ),
                      },
                    ]}
                  />
                )}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
