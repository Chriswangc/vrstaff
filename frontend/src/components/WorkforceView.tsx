/**
 * ============================================================
 * WorkforceView.tsx — 数字员工工作台
 * ============================================================
 * 三个 Tab: 员工名册 / 任务台 / 审批中心
 *
 * ⭐ 为什么是**一个**视图三个 Tab, 而不是三个独立页面:
 *   三者共享同一份任务上下文(见 stores/workforce.ts 的说明)。拆成三个
 *   页面会让"批完之后任务状态变了但审批列表没变"这种不一致变得很容易发生,
 *   而它的症状是"用户以为没批成功, 于是又批一次"。
 *
 * ⭐ 名册 Tab 的 handoff 箭头为什么是**只读展示**:
 *   转交由员工在任务执行中自行发起(受 handoff.plan_handoff 的边校验与
 *   跳数上限约束)。让人工在名册上点一下就转交, 等于开一个绕过那两层约束
 *   的后门 —— 那正是 actions/bus 存在的意义要防的事。
 *
 * 对应后端 backend/app/api/tasks.py
 */

import { useEffect, useState } from 'react'
import {
  Tabs,
  Table,
  Tag,
  Card,
  Space,
  Button,
  Empty,
  Tooltip,
  Select,
  Input,
  Modal,
  Form,
  App as AntApp,
  Alert,
  Descriptions,
  Timeline,
  Spin,
} from 'antd'
import {
  ReloadOutlined,
  CheckOutlined,
  CloseOutlined,
  ArrowRightOutlined,
  ExclamationCircleOutlined,
} from '@ant-design/icons'
import {
  useWorkforceStore,
  STATUS_LABELS,
  RISK_LABELS,
  ACTION_LABELS,
  APPROVAL_LABELS,
  SOURCE_LABELS,
  RUNNABLE_STATUSES,
  pendingApprovalCount,
  pendingApprovalUnavailable,
  isAllTasksScope,
} from '../stores/workforce'
import { useAuthStore } from '../stores/auth'
// ⭐ 自定义工作流（工作流模式）—— 建任务时可选一套步骤清单。
import { useWorkflowsStore } from '../stores/workflows'
// 403 与其它错误必须能分开: "你没权限" 与 "服务端挂了" 是两句话 (8-O 的规矩)。
import { isForbiddenError } from '../api/client'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase, countLabel } from './fetchState'
import FetchNotice from './FetchNotice'
import type { TaskItem, ApprovalItem, TaskActionItem, TaskStatus } from '../api/tasks'
import { statusTone, riskTone, actionTone } from '../theme/semantic'
import SemanticTag from './SemanticTag'
// ⭐⭐ 「计划步骤」卡是**共享组件**（员工工作台也画同一张卡）⇒ 规则只写一处。
import PlanStepsCard from './PlanStepsCard'
import DegradedBadge, { DegradationList } from './DegradedBadge'
import CountBadge, { UnknownCountBadge } from './CountBadge'

function RiskTag({ level }: { level: string }) {
  return (
    <Tooltip title={`风险档 ${level}`}>
      {/* ⭐ SemanticTag 受控色: 曾直接 `<Tag color={var()}>`, antd 把 var()
          当"自定义色"做反色处理 → 深底白字, 白字压我们的浅色 token 底
          对比度崩坏。D3 之后禁止再出现这种写法。 */}
      <SemanticTag tone={riskTone(level)}>{RISK_LABELS[level]?.text ?? level}</SemanticTag>
    </Tooltip>
  )
}

/**
 * ⭐⭐ 2026-10-30 批次 8-O: 这里从「角色名名单」换成「**权限码**」。
 *
 *   原来: `const TASK_MANAGE_ROLES = ['admin', 'editor']`
 *   现在: 直接用后端下发的权限码(user.permissions)。
 *
 *   为什么必须换: 自定义角色在 user.roles 里是 `role_<hex12>`,
 *   按角色名判 ⇒ 自定义角色**一个能力都判不出来** ⇒ 管理员给它配了
 *   task:create + action:execute、后端也放行了, 但界面上「新建任务」
 *   「运行」按钮就是不出现 ⇒ 界面显示的权限与实际生效的权限脱节。
 *
 *   后端的口径(app/rbac.py::_SYSTEM_ROLE_PERMS, 真相在后端):
 *     task:create    → admin, editor
 *     action:execute → admin, editor
 *     action:approve → 仅 admin
 *
 * 这里只用来"别给注定 403 的用户摆一个点不动的按钮" —— **不是安全边界**,
 * 后端 require_permission 才是。
 *
 * ⚠️ 审批权**不**在这里: 能发起、能跑 ≠ 能批 ——
 *   审批与执行的分离是数字员工的核心安全属性, 靠权限层保证, 不是靠藏按钮。
 */

/**
 * 任务台 / 审批中心 (P0 过渡形态)
 *
 * ⚠️ 名册已独立成首屏 (EmployeesRoster, 卡片 + SVG 头像), 本组件不再
 *    承载名册 tab —— 同一个"名册"用表格和卡片各渲染一次, 会让用户
 *    以为是两套数据。rosterColumns 常量已随之删除(见下方说明)。
 *
 * `initialTab` 让 App 能把任务台/审批中心路由到同一个组件的对应页签。
 */
export default function WorkforceView({
  initialTab = 'tasks',
}: {
  initialTab?: 'tasks' | 'approvals'
}) {
  const { message } = AntApp.useApp()
  const store = useWorkforceStore()
  const workflowStore = useWorkflowsStore()
  const [tab, setTab] = useState<string>(initialTab)
  const [newOpen, setNewOpen] = useState(false)
  const [form] = Form.useForm()

  // ⭐ 可选的工作流（只列**启用中**的 —— 停用的不该被新任务选中）
  const activeWorkflows = workflowStore.workflows.filter((w) => w.active)

  // ⚠️ 只在**打开新建弹窗时**取工作流列表 —— 平时不打扰, 也不白取。
  useEffect(() => {
    if (!newOpen) return
    void workflowStore.load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newOpen])

  // ⭐⭐ 批次 8-T: 任务台取不到任务时, antd Table 会渲染**默认的「暂无数据」**
  //   —— 那是在说"确实没有任务", 而真相是请求挂了。
  //   ⇒ 显式声明 emptyText: 由共享判定决定显示「取不到」还是「还没有任务」。
  //   ⚠️ 任务槽位是**共享**的 ⇒ 只认**全量作用域**的失败。
  const tasksErrorIsMine = isAllTasksScope(store.tasksScope) ? store.tasksError : null
  const taskPhase = fetchPhase({
    loading: store.loadingTasks,
    error: tasksErrorIsMine,
    count: store.tasks.length,
  })

  useEffect(() => {
    store.loadRoster()
    store.loadTasks()
    store.loadApprovals()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const employeeName = (id: string) =>
    store.employees.find((e) => e.employee_id === id)?.display_name ?? id

  /**
   * ⭐ 能力判断 = 有没有那个**权限码** (2026-10-30 批次 8-O)。
   *
   * ⚠️ 这里藏按钮**不是**安全措施(后端 require_permission 才是), 目的只是
   *   别给一个注定 403 的用户摆一个点不动的按钮。
   * ⚠️ 选择器里**不能**写 `s.user?.permissions ?? []` —— 那每次都返回**新数组**,
   *   zustand 的 getSnapshot 拿到不稳定的引用会触发 React 的
   *   "getSnapshot should be cached" 告警/无限重渲染。取稳定引用, 派生在下面做。
   */
  const userPermissions = useAuthStore((s) => s.user?.permissions)
  /** 建任务 = task:create; 驱动执行 = action:execute (后端同一套码)。 */
  const canCreateTask = !!userPermissions?.includes('task:create')
  const canRunTask = !!userPermissions?.includes('action:execute')

  // ⭐ 审批中心的徽标数是**待批总数** (2026-10-30 批次 8-L),
  //   不是"这一页有几条" —— 后端按同一 status 过滤算好 total。
  // ⭐ 8-P: 这个数是「status 这个集合的总数」⇒ 口径不是 pending 就不显示。
  // ⭐⭐ 8-AA: **不许**兜底成 0 —— 兜底会把「取不到」变成「真的是 0」。
  const pendingCount = pendingApprovalCount(store)
  // ⭐⭐ 8-AA: 「取不到」必须**有话可说** —— 问号徽标, 不许空着。
  const approvalsUnavailable = pendingApprovalUnavailable(store)

  /** 手动驱动任务: 跑完把结果讲清楚(推进到哪 / 停在审批 / 没能推进)。 */
  const handleRun = async (task: TaskItem) => {
    try {
      const res = await store.runTask(task.task_id)
      if (res.waiting_approval) {
        message.warning('该任务停在审批环节了 —— 请到「审批中心」处理待办')
      } else if (res.skipped) {
        message.info(`任务没有推进: ${res.skipped}`)
      } else {
        message.success(`任务已推进到「${STATUS_LABELS[res.status as TaskStatus] ?? res.status}」`)
      }
    } catch (e: any) {
      message.error(`运行失败: ${e?.message ?? e}`)
    }
  }

  const taskColumns = [
    {
      title: '任务',
      dataIndex: 'title',
      // F1: 标题列补 ellipsis —— 员工工作台里同一份数据有截断, 这里没有;
      //   长标题会把行高顶爆。antd 原生 ellipsis, 不手写 render。
      ellipsis: true as const,
    },
    {
      title: '受理员工',
      dataIndex: 'employee_id',
      render: (v: string) => employeeName(v),
    },
    {
      title: '状态',
      dataIndex: 'status',
      render: (s: TaskStatus, t: TaskItem) => (
        <span className="workforce-task-status-cell">
          <SemanticTag tone={statusTone(s)}>{STATUS_LABELS[s] ?? s}</SemanticTag>
          {/* ⭐ 2026-12-04 P1: 「完成了但结果不完整」要看得见。
              降级不是状态 ⇒ 独立于状态标签的一个标记(判定见 DegradedBadge)。 */}
          <DegradedBadge task={t} />
        </span>
      ),
    },
    {
      title: '来源',
      dataIndex: 'source',
      // ⭐ 来源是内部枚举(manual|event|schedule)。同表"状态"列已经翻成
      //   中文了, 这一列还摆英文 ⇒ 同一张表两个口径(2026-10-30 批次 8-N)。
      render: (v: string) => <Tag>{SOURCE_LABELS[v] ?? v}</Tag>,
    },
    { title: '创建时间', dataIndex: 'created_at', width: 190 },
    {
      title: '操作',
      key: 'actions',
      width: 96,
      render: (_: unknown, t: TaskItem) =>
        canRunTask && RUNNABLE_STATUSES.includes(t.status) ? (
          <Tooltip title="驱动这个任务执行一遍(会真的发动作)">
            <Button
              size="small"
              type="primary"
              loading={store.runningTaskId === t.task_id}
              // ⚠️ 必须挡掉行点击: 整行的 onClick 是"选中看详情",
              //   不 stopPropagation 的话点运行会同时选中任务, 详情面板
              //   在运行途中展开, 读起来像"点了按钮什么都没发生"。
              onClick={(e) => {
                e.stopPropagation()
                void handleRun(t)
              }}
            >
              运行
            </Button>
          </Tooltip>
        ) : null,
    },
  ]

  const selected = store.tasks.find((t) => t.task_id === store.selectedTaskId)

  // ⭐⭐⭐ 8-X: 动作明细面板的相位 —— 「取不到」与「没有」必须可区分,
  //   且**还在取**时不能说"没有动作"。
  //   背景: 批次 8-T 在**任务列表**上做对了(取不到 vs 没有),
  //   唯独这一页的动作账本卡片与状态流转时间线直接渲染空态 ⇒
  //   端点一失败, 界面就断言「该任务尚未执行任何动作」+「暂无流转记录」。
  //   ⇒ 8-X 把这两处也接上共享判定 (fetchPhase) 与共享呈现 (FetchNotice)。
  //   ⚠️ 账本与时间线**各算各的相位**: 两者来自同一次请求, 但**条数不同**
  //   (有状态流转的任务可能一个动作都没有) ⇒ 共用一个 count 会让
  //   "有流转但没动作"被画成"没有流转"。
  const detailPhase = fetchPhase({
    loading: store.loadingTaskDetail,
    error: store.detailError,
    count: store.selectedActions.length,
  })
  const eventsPhase = fetchPhase({
    loading: store.loadingTaskDetail,
    error: store.detailError,
    count: store.selectedEvents.length,
  })

  // ------------------------------------------------------------
  // 审批中心
  // ------------------------------------------------------------

  const approvalColumns = [
    {
      title: '审批单',
      dataIndex: 'id',
      width: 90,
      render: (v: number) => <code>#{v}</code>,
    },
    {
      title: '任务',
      dataIndex: 'task_id',
      render: (v: string, a: ApprovalItem) => {
        const t = store.tasks.find((x) => x.task_id === v)
        // ⭐ 优先用**后端 JOIN 出来的** task_title(2026-10-30 批次 8-N):
        //   store.tasks 只是**已加载的那一页**, 审批单的任务常常不在里面
        //   ⇒ 旧写法会漏出裸 task_id。
        //   三级回落: 后端 JOIN → 本地 store → 裸 id(最后一级至少是真的)。
        return (
          <a onClick={() => store.selectTask(v)} className="workforce-task-link">
            {a?.task_title ?? t?.title ?? v}
          </a>
        )
      },
    },
    {
      title: '发起人',
      dataIndex: 'requested_by',
      width: 110,
      // ⭐ 显示**人名**, 原始 id 放 tooltip(2026-10-30 批次 8-N)。
      //   后端解析不出来时回落成原始 id —— 那至少是真的;
      //   编一个名字比显示 id 危险(它会把两个不同的人显示成同一个)。
      render: (_: unknown, a: ApprovalItem) => {
        const raw = a?.requested_by ?? ''
        const name = a?.requested_by_name
        if (!name) return raw || '—'
        if (name === raw) return name
        return (
          <Tooltip title={raw}>
            <span>{name}</span>
          </Tooltip>
        )
      },
    },
    {
      title: '决定',
      width: 170,
      render: (_: unknown, a: ApprovalItem) => (
        <Space>
          <Tooltip title="批准">
            <Button
              size="small"
              type="primary"
              // ⚠️ aria-label 不是装饰: Tooltip 的 title **只在悬停时进入 DOM**,
              //   不是按钮的可访问名。没有它这个按钮对读屏器是"无名按钮",
              //   浏览器测试也永远定位不到 —— 而审批是本页最该被点到的操作。
              aria-label="批准"
              icon={<CheckOutlined />}
              loading={store.deciding === a.id}
              onClick={async () => {
                // ⭐ 提示必须跟**后端返回的实际状态**走, 不能无条件报成功。
                //   实测: 点一个已过期的审批单, 后端 A4 语义原样返回
                //   status='expired' (HTTP 200), 旧代码弹"已批准" —— 谎报。
                try {
                  const row = await store.decide(a.id, true)
                  if (row.status === 'approved') {
                    // ⭐⭐⭐ 8-X: **定案 ≠ 任务跑起来了**。
                    //   后端恢复执行失败时不会回滚定案(定案是事实), 而是把失败
                    //   写进 `resume.error` 一并返回 ⇒ 前端以前无条件弹
                    //   「已批准, 任务将自动继续执行」, 而任务其实停在原地 ——
                    //   那是**界面许诺做不到的事**。
                    const resumeError = row.resume?.error
                    if (resumeError) {
                      message.warning(`已批准, 但任务没有自动继续执行: ${resumeError}`)
                    } else {
                      message.success('已批准, 任务将自动继续执行')
                    }
                  } else if (row.status === 'expired') {
                    message.warning('该审批单已过期, 不能再批')
                  } else {
                    message.info(
                      `审批单当前状态: ${APPROVAL_LABELS[row.status] ?? row.status}, 未变更`,
                    )
                  }
                } catch (e: any) {
                  message.error(e?.message || '审批操作失败')
                }
              }}
            />
          </Tooltip>
          <Tooltip title="拒绝">
            <Button
              size="small"
              danger
              aria-label="拒绝"
              icon={<CloseOutlined />}
              loading={store.deciding === a.id}
              onClick={async () => {
                try {
                  const row = await store.decide(a.id, false, '审批人拒绝')
                  if (row.status === 'rejected') {
                    // ⭐⭐⭐ 8-X: 与批准同一款判据 —— 拒绝后"动作会被标记为已拒绝"
                    //   也可能没发生(恢复失败), 那就不能说成已经发生了。
                    const resumeError = row.resume?.error
                    if (resumeError) {
                      message.warning(
                        `已拒绝, 但动作状态没有落成「${ACTION_LABELS.REJECTED}」: ${resumeError}`,
                      )
                    } else {
                      message.info(`已拒绝, 动作状态将标记为「${ACTION_LABELS.REJECTED}」`)
                    }
                  } else if (row.status === 'expired') {
                    message.warning('该审批单已过期, 不能再拒')
                  } else {
                    message.info(
                      `审批单当前状态: ${APPROVAL_LABELS[row.status] ?? row.status}, 未变更`,
                    )
                  }
                } catch (e: any) {
                  message.error(e?.message || '审批操作失败')
                }
              }}
            />
          </Tooltip>
        </Space>
      ),
    },
  ]


  // ⚠️ rosterColumns 已删: 名册表已独立成首屏卡阵(EmployeesRoster),
  //   同一份数据用表格 + 卡片各渲染一次, 用户会以为是两套。

  return (
    <div className="wf-block-p">
      <Tabs
        activeKey={tab}
        onChange={setTab}
        items={[
          {
            key: 'tasks',
            // ⭐ 徽标数是**总数**不是"这一页有几条" (2026-10-30 批次 8-L)。
            //   旧写法用 store.tasks.length ⇒ 超过 limit(50) 时永久封顶。
            // ⭐⭐⭐ 批次 8-AB: 计数有**三态**, 不能只判 "error":
            //   旧写法 `taskPhase === 'error' ? '—' : store.tasksTotal` 有两处不对 ——
            //     ① **加载中**走 else 分支 ⇒ 显示 store 的初始值 **0**
            //        ⇒ "还没取过"被渲染成"真的是 0"(§172 的两个状态被压成一个);
            //     ② **取不到**显示 '—' ⇒ 而 '—' 是"还没取到"的语言
            //        ⇒ "取过了但取挂了"被说成"还没取到"(同样违反 §172)。
            //   ⇒ 现在统一走共享判定 countLabel(): 取不到 ⇒ '?'; 还在取/没取过 ⇒ '—'; 真值 ⇒ N。
            label: `任务台 (${countLabel({ count: store.tasksTotal, phase: taskPhase })})`,
            children: (
              <Space direction="vertical" size={12} className="fe-control-full">
                <Space>
                  <Button icon={<ReloadOutlined />} onClick={() => store.loadTasks()}>
                    刷新
                  </Button>
                  {/* ⚠️ 只有 task:create 权限的用户才看得到这个入口 ——
                      viewer 点它只会拿到一个 403。权限仍由后端把关, 这里只是
                      别给注定失败的按钮。⭐ 8-O: 判据从角色名换成权限码 ——
                      自定义角色被授予 task:create 就该看得见。 */}
                  {canCreateTask && (
                    <Button type="primary" onClick={() => setNewOpen(true)}>
                      新建任务
                    </Button>
                  )}
                </Space>
                <Table
                  rowKey="task_id"
                  dataSource={store.tasks}
                  columns={taskColumns}
                  loading={store.loadingTasks}
                  // ⚠️ 密度必须与其余 6 张表一致: 全站表格统一 size="small",
                  //   这里曾是 "middle", 于是任务台比其他表高一档, 看起来像两套系统。
                  size="small"
                  // ⭐⭐ 批次 8-T: **必须显式声明 emptyText** ——
                  //   不声明就落回 antd 的默认「暂无数据」, 于是失败与真空**同形**。
                  locale={{
                    emptyText: (
                      <FetchNotice
                        phase={taskPhase}
                        error={tasksErrorIsMine}
                        emptyText="还没有任务 —— 在「新建任务」里派一个活。"
                        onRetry={() => void store.loadTasks()}
                      />
                    ),
                  }}
                  onRow={(r: TaskItem) => ({
                    onClick: () => store.selectTask(r.task_id),
                    style:
                      store.selectedTaskId === r.task_id
                        ? { background: 'var(--brand-soft)', cursor: 'pointer' }
                        : { cursor: 'pointer' },
                  })}
                />
                {selected && (
                  <>
                    {/* ⭐ 计划步骤（工作流模式或自动计划）——
                        任务详情此前只画动作账本 ⇒ 用户看不到「这一步要做什么」；
                        工作流模式更是把用户写的步骤藏起来了。

                        ⚠️⚠️ 2026-12-09 浏览器级整轮实测修: 标题**只写「计划步骤」**,
                        **不重复任务标题** ——
                        任务标题是**用户自己写的**, 可能含「动作账本」这类字样;
                        而任务详情里同时存在「动作账本 — {任务标题}」那张卡
                        ⇒ 既有浏览器级用例按 `hasText: '动作账本'` 定位账本卡
                        ⇒ 本卡一旦也带上任务标题, 就会**同时命中两张卡**
                        ⇒ 账本行数被算成「账本行 + 计划行」(实测 1 行期望数到 3 行)。
                        ⇒ 口径: **详情区里每张卡的标题不重复任务标题**。

                        ⭐⭐⭐ 2026-12-09: 本卡已抽成**共享组件**
                        （components/PlanStepsCard.tsx）—— 员工工作台也画同一张卡 ⇒
                        「列名不许与同屏别处重名」这条界面级纪律**只写一处**。 */}
                    <PlanStepsCard planJson={selected.plan_json} />
                    <Card size="small" title={`动作账本 — ${selected.title}`}>
                      <Descriptions size="small" column={2} className="fe-desc-gap">
                        <Descriptions.Item label="目标">{selected.goal || '—'}</Descriptions.Item>
                        <Descriptions.Item label="验收标准">
                          {selected.acceptance_criteria || '—'}
                        </Descriptions.Item>
                      </Descriptions>
                      {/* ⭐ 2026-12-04 P1: 任务卡上标了「有降级」, 这里必须说清
                          降级了什么 —— 只标不说, 用户还得自己去翻 trace。 */}
                      <DegradationList task={selected} />
                      {detailPhase === 'ready' ? (
                      <Table
                        rowKey="id"
                        size="small"
                        pagination={false}
                        dataSource={store.selectedActions}
                        // ⭐ 批次 8-T: 必须显式接管空态 (外层已判空, 这里兜底防漏)。
                        locale={{ emptyText: '该任务尚未执行任何动作' }}
                        columns={[
                          { title: '#', dataIndex: 'step_index', width: 50 },
                          { title: '工具', dataIndex: 'tool_name' },
                          {
                            title: '风险',
                            dataIndex: 'risk_level',
                            width: 110,
                            render: (v: string) => <RiskTag level={v} />,
                          },
                          {
                            title: '结果',
                            dataIndex: 'status',
                            width: 140,
                            // ⭐ 原始英文枚举(EXECUTED/FAILED/...) → 中文
                            //   (2026-10-30 批次 8-N)。同表"风险"列已经是中文,
                            //   而结果列摆英文 ⇒ 同表两个口径。
                            render: (v: string) => (
                              <SemanticTag tone={actionTone(v)}>{ACTION_LABELS[v] ?? v}</SemanticTag>
                            ),
                          },
                          {
                            title: '审批人',
                            dataIndex: 'approved_by',
                            width: 100,
                            // ⭐ 原始 id → 人名(后端解析)。解析不出来回落原始值。
                            render: (v: string | null, row?: TaskActionItem) => {
                              const name = row?.approved_by_name
                              if (!name) return v ?? <span className="workforce-approver-fallback">—</span>
                              if (name === v) return name
                              return (
                                <Tooltip title={v ?? ''}>
                                  <span>{name}</span>
                                </Tooltip>
                              )
                            },
                          },
                          {
                            title: '错误',
                            dataIndex: 'error',
                            render: (v: string | null) =>
                              v ? (
                                <span className="workforce-approver-mismatch">{v}</span>
                              ) : (
                                <span className="workforce-approver-empty">—</span>
                              ),
                          },
                        ]}
                      />
                      ) : detailPhase === 'loading' ? (
                        // ⭐ 还在取 ⇒ 说"还在取", 不说"没有动作"。
                        <div className="fe-center-box">
                          <Spin />
                        </div>
                      ) : (
                        <FetchNotice
                          phase={detailPhase}
                          error={store.detailError}
                          emptyText={<Empty description="该任务尚未执行任何动作" />}
                          onRetry={() => void store.selectTask(store.selectedTaskId)}
                        />
                      )}
                  </Card>
                  {/* ⭐ 状态流转时间线 (P2 ⑭ 转交可视化): task_events 是
                      审计的唯一真相 —— "任务被谁接手过 / 什么时候等的审批 /
                      为什么失败"都在这里, 只看动作账本看不到这些。 */}
                  <Card size="small" title="状态流转">
                    {eventsPhase === 'ready' ? (
                      <Timeline
                        items={store.selectedEvents.map((ev) => ({
                          // Timeline 的 color 是纯色圆点, 不走 Tag 的反色逻辑,
                          // var() 可直接用 (semantic.ts 是唯一色源)
                          color: statusTone(ev.to_status),
                          children: (
                            <div key={ev.id}>
                              <span className="workforce-transition-label">
                                {STATUS_LABELS[ev.from_status as TaskStatus] ?? ev.from_status} →{' '}
                                {STATUS_LABELS[ev.to_status as TaskStatus] ?? ev.to_status}
                              </span>
                              {/* ⭐ 8-O: 操作者显示**人名**(2026-10-30 补 8-N 的第三个渲染点)。
                                  actor 的形态有 user:<id> / employee:<id> / system / queue 四种,
                                  直接摆出来等于把内部标识摊给读者。解析不出来时回落到原始值。 */}
                              <span className="workforce-event-actor">
                                {ev.actor_name ?? ev.actor}
                              </span>
                              <div className="workforce-event-reason">{ev.reason || '—'}</div>
                              <div className="workforce-muted-note">
                                {new Date(ev.created_at).toLocaleString()}
                              </div>
                            </div>
                          ),
                        }))}
                      />
                      ) : eventsPhase === 'loading' ? (
                        <div className="fe-center-box">
                          <Spin />
                        </div>
                      ) : (
                        <FetchNotice
                          phase={eventsPhase}
                          error={store.detailError}
                          emptyText={<Empty description="暂无流转记录" />}
                          compact
                        />
                      )}
                  </Card>
                </>
                )}
              </Space>
            ),
          },
          {
            key: 'approvals',
            label: (
              <span>
                审批中心{' '}
                {/* ⭐⭐⭐ 8-AA: 「取不到」**占住数字的位置** ——
                    什么都不显示 = 与「真的是 0」不可区分 ⇒ 审批被静默跳过。 */}
                {approvalsUnavailable ? (
                  <UnknownCountBadge size="small" title="待审批数取不到" className="fe-badge-gap" />
                ) : pendingCount != null && pendingCount > 0 ? (
                  <CountBadge count={pendingCount} className="fe-badge-gap" />
                ) : null}
              </span>
            ),
            children: (
              <Space direction="vertical" size={12} className="fe-control-full">
                <Alert
                  type="info"
                  showIcon
                  message="审批与执行是分开的"
                  description="只有 action:approve 权限能批(默认角色里只有 admin 有, 但管理员可以把它授给自定义角色); 发起人不能自己批自己的动作。已批准的动作会由任务自动继续执行 —— 若恢复失败, 这里会给出失败原因。"
                />
                {/* ⭐⭐ 取不到待办时**不许**显示空态 (2026-10-29 批次 8-F)。
                    背景: 审批中心以前只有一个 `approvals` 数组, 取不到时它停在
                    初值 [] ⇒ antd Table 渲染成空态「当前没有待审批的动作」。
                    于是 editor 打开审批中心(后端 403, 因为 action:approve
                    只有 admin)看到的是"没有待批的东西" ——
                    **把「我没权限看」演成了「没有待办」**。用户会安心离开,
                    审批就这么被静默跳过了。
                    ⭐ 与虚拟办公室那条「unknown 必须存在」同族:
                    "算不出来" 与 "算出来是没有" 必须在界面上可区分。
                    ⭐ 断言写在「空态文案**不出现**」上, 而不是「出现了某个
                    错误文案」—— 前者钉住的是**后果**(用户不会误读),
                    后者钉住的是**措辞**(换个说法就假红)。 */}
                {store.approvalsForbidden ? (
                  <div data-testid="approvals-forbidden">
                    <Alert
                      type="warning"
                      showIcon
                      message="你没有审批权限"
                      description="查看与审批待办需要 action:approve 权限(默认角色里只有 admin 有, 但它可以被授给自定义角色)。这不是「没有待办」—— 是你看不到别人的待办。"
                    />
                  </div>
                ) : store.approvalsLoadError ? (
                  <div data-testid="approvals-load-error">
                    <Alert
                      type="error"
                      showIcon
                      message="审批待办加载失败"
                      description={store.approvalsLoadError}
                    />
                  </div>
                ) : (
                  <Table
                    rowKey="id"
                    dataSource={store.approvals}
                    columns={approvalColumns}
                    loading={store.loadingApprovals}
                    /* F1: middle → small —— 本文件 427 行注释自己写着
                       「全站表格统一 size=small」, 同一文件的审批表破了它 */
                    size="small"
                    locale={{ emptyText: <Empty description="当前没有待审批的动作" /> }}
                  />
                )}
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title="新建任务"
        open={newOpen}
        onCancel={() => setNewOpen(false)}
        onOk={async () => {
          // ⚠️ 表单校验失败**也会 reject** —— 它带 errorFields, 不是接口错误。
          //   那种情况 antd 已经在字段上标红了, 再弹一个 toast 就是双重报错。
          try {
            const v = await form.validateFields()
            await store.createTask(v)
            setNewOpen(false)
            form.resetFields()
            message.success('任务已创建并派单')
          } catch (e: any) {
            if (e?.errorFields) return // 表单没填对: 字段上已经标红了
            message.error(
              isForbiddenError(e) ? '你没有创建任务的权限' : `创建失败: ${e?.message ?? e}`,
            )
          }
        }}
      >
        <Form form={form} layout="vertical" className="fe-form-gap-sm">
          <Form.Item name="title" label="标题" rules={[{ required: true }]}>
            <Input placeholder="例如: 提交 8 月差旅报销" />
          </Form.Item>
          {/* ⭐⭐ 受理员工排在**工作流之前**（2026-12-09 浏览器级回归实测修）:
              既有浏览器级用例按「弹窗里第一个 Select」来选受理员工
              (`getByRole('dialog').locator('.ant-select-selector').first()`)
              ⇒ 把「工作流」Select 放在员工前面会让那些用例**选错人**
              (症状: "没有选中 IT 服务台")。
              ⇒ 口径: **受理员工永远是弹窗里的第一个 Select** ——
                新增表单项一律排在它**后面**, 不动既有断言。 */}
          <Form.Item name="employee_id" label="派给哪个员工" rules={[{ required: true }]}>
            <Select
              options={store.employees.map((e) => ({
                value: e.employee_id,
                label: `${e.display_name} — ${e.title}`,
              }))}
              placeholder="选择受理员工"
            />
          </Form.Item>
          {/* ⭐ 自定义工作流（可选）—— 选了它, 任务就按这套步骤跑,
              不再由模型现编计划（后端跳过初始化器）。 */}
          <Form.Item name="workflow_id" label="工作流（可选）">
            <Select
              allowClear
              placeholder="不指定 —— 由模型自动拆步骤"
              options={activeWorkflows.map((w) => ({
                value: w.workflow_id,
                label: `${w.name}（${w.steps?.length ?? 0} 步）`,
              }))}
              onChange={(v) => {
                // ⭐ 定义里的默认员工 ⇒ 员工栏**空着时**才预填（用户仍可改）
                const w = activeWorkflows.find((x) => x.workflow_id === v)
                if (w?.default_employee_id && !form.getFieldValue('employee_id')) {
                  form.setFieldsValue({ employee_id: w.default_employee_id })
                }
              }}
            />
          </Form.Item>
          {workflowStore.error && (
            <div className="workforce-wf-hint">
              工作流列表取不到（{workflowStore.error}）—— 仍可按自动计划派单。
            </div>
          )}
          <Form.Item name="goal" label="目标">
            <Input.TextArea rows={2} placeholder="做完什么算完成" />
          </Form.Item>
          <Form.Item name="acceptance_criteria" label="验收标准">
            <Input.TextArea rows={2} placeholder="可断言的完成条件" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
