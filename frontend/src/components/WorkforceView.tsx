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
  Badge,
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
  RUNNABLE_STATUSES,
} from '../stores/workforce'
import { useAuthStore } from '../stores/auth'
import type { TaskItem, ApprovalItem, TaskStatus } from '../api/tasks'
import { statusTone, riskTone, actionTone } from '../theme/semantic'
import SemanticTag from './SemanticTag'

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
 * ⭐ 角色 → 权限的**镜像** (真相在后端 app/rbac.py::_SYSTEM_ROLE_PERMS)。
 *
 *   task:create    → admin, editor
 *   action:execute → admin, editor
 *   action:approve → 仅 admin
 *
 * 这里只用来"别给注定 403 的用户摆一个点不动的按钮" —— **不是安全边界**,
 * 后端 require_permission 才是。将来权限矩阵变了, 这里要跟着改。
 *
 * ⚠️ 审批权**不在**这个集合里: editor 能发起、能跑, 但批不了 ——
 *   审批与执行的分离是数字员工的核心安全属性, 靠权限层保证, 不是靠藏按钮。
 */
const TASK_MANAGE_ROLES = ['admin', 'editor']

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
  const [tab, setTab] = useState<string>(initialTab)
  const [newOpen, setNewOpen] = useState(false)
  const [form] = Form.useForm()

  useEffect(() => {
    store.loadRoster()
    store.loadTasks()
    store.loadApprovals()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const employeeName = (id: string) =>
    store.employees.find((e) => e.employee_id === id)?.display_name ?? id

  /**
   * ⭐ 能不能驱动任务执行 = 有没有 action:execute 权限。
   *
   * ⚠️ 这里藏按钮**不是**安全措施(后端 require_permission 才是), 目的只是
   *   别给一个注定 403 的用户摆一个点不动的按钮。
   * ⚠️ 选择器里**不能**写 `s.user?.roles ?? []` —— 那每次都返回**新数组**,
   *   zustand 的 getSnapshot 拿到不稳定的引用会触发 React 的
   *   "getSnapshot should be cached" 告警/无限重渲染。取稳定引用, 派生在下面做。
   */
  const userRoles = useAuthStore((s) => s.user?.roles)
  const canManageTasks = TASK_MANAGE_ROLES.some((r) => (userRoles ?? []).includes(r))

  const pendingCount = store.approvals.length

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
    { title: '任务', dataIndex: 'title' },
    {
      title: '受理员工',
      dataIndex: 'employee_id',
      render: (v: string) => employeeName(v),
    },
    {
      title: '状态',
      dataIndex: 'status',
      render: (s: TaskStatus) => (
        <SemanticTag tone={statusTone(s)}>{STATUS_LABELS[s] ?? s}</SemanticTag>
      ),
    },
    {
      title: '来源',
      dataIndex: 'source',
      render: (v: string) => <Tag>{v}</Tag>,
    },
    { title: '创建时间', dataIndex: 'created_at', width: 190 },
    {
      title: '操作',
      key: 'actions',
      width: 96,
      render: (_: unknown, t: TaskItem) =>
        canManageTasks && RUNNABLE_STATUSES.includes(t.status) ? (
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
      render: (v: string) => {
        const t = store.tasks.find((x) => x.task_id === v)
        return (
          <a onClick={() => store.selectTask(v)} style={{ cursor: 'pointer' }}>
            {t?.title ?? v}
          </a>
        )
      },
    },
    { title: '发起人', dataIndex: 'requested_by', width: 110 },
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
                await store.decide(a.id, true)
                message.success('已批准, 任务将自动继续执行')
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
                await store.decide(a.id, false, '审批人拒绝')
                message.info('已拒绝')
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
    <div style={{ padding: 'var(--space-4)', height: '100%', overflow: 'auto' }}>
      <Tabs
        activeKey={tab}
        onChange={setTab}
        items={[
          {
            key: 'tasks',
            label: `任务台 (${store.tasks.length})`,
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Space>
                  <Button icon={<ReloadOutlined />} onClick={() => store.loadTasks()}>
                    刷新
                  </Button>
                  {/* ⚠️ 只有 task:create 权限(admin/editor)的用户才看得到这个入口 ——
                      viewer 点它只会拿到一个 403。权限仍由后端把关, 这里只是
                      别给注定失败的按钮。 */}
                  {canManageTasks && (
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
                    <Card size="small" title={`动作账本 — ${selected.title}`}>
                      <Descriptions size="small" column={2} style={{ marginBottom: 12 }}>
                        <Descriptions.Item label="目标">{selected.goal || '—'}</Descriptions.Item>
                        <Descriptions.Item label="验收标准">
                          {selected.acceptance_criteria || '—'}
                        </Descriptions.Item>
                      </Descriptions>
                      {store.selectedActions.length === 0 ? (
                        <Empty description="该任务尚未执行任何动作" />
                      ) : (
                      <Table
                        rowKey="id"
                        size="small"
                        pagination={false}
                        dataSource={store.selectedActions}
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
                            render: (v: string) => (
                              <SemanticTag tone={actionTone(v)}>{v}</SemanticTag>
                            ),
                          },
                          {
                            title: '审批人',
                            dataIndex: 'approved_by',
                            width: 100,
                            render: (v: string | null) => v ?? <span style={{ opacity: 0.5 }}>—</span>,
                          },
                          {
                            title: '错误',
                            dataIndex: 'error',
                            render: (v: string | null) =>
                              v ? (
                                <span style={{ color: 'var(--danger)' }}>{v}</span>
                              ) : (
                                <span style={{ opacity: 0.4 }}>—</span>
                              ),
                          },
                        ]}
                      />
                    )}
                  </Card>
                  {/* ⭐ 状态流转时间线 (P2 ⑭ 转交可视化): task_events 是
                      审计的唯一真相 —— "任务被谁接手过 / 什么时候等的审批 /
                      为什么失败"都在这里, 只看动作账本看不到这些。 */}
                  <Card size="small" title="状态流转">
                    {store.selectedEvents.length === 0 ? (
                      <Empty description="暂无流转记录" />
                    ) : (
                      <Timeline
                        items={store.selectedEvents.map((ev) => ({
                          // Timeline 的 color 是纯色圆点, 不走 Tag 的反色逻辑,
                          // var() 可直接用 (semantic.ts 是唯一色源)
                          color: statusTone(ev.to_status),
                          children: (
                            <div key={ev.id}>
                              <span style={{ fontWeight: 600 }}>
                                {STATUS_LABELS[ev.from_status as TaskStatus] ?? ev.from_status} →{' '}
                                {STATUS_LABELS[ev.to_status as TaskStatus] ?? ev.to_status}
                              </span>
                              <span style={{ marginLeft: 8, opacity: 0.65 }}>{ev.actor}</span>
                              <div style={{ opacity: 0.8 }}>{ev.reason || '—'}</div>
                              <div style={{ opacity: 0.45, fontSize: 12 }}>
                                {new Date(ev.created_at).toLocaleString()}
                              </div>
                            </div>
                          ),
                        }))}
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
                {pendingCount > 0 && (
                  <Badge count={pendingCount} style={{ marginLeft: 4 }} />
                )}
              </span>
            ),
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Alert
                  type="info"
                  showIcon
                  message="审批与执行是分开的"
                  description="只有 action:approve 权限(当前是 admin)能批; 发起人不能自己批自己的动作。已批准的动作会由任务自动继续执行, 不需要人工再点一次。"
                />
                <Table
                  rowKey="id"
                  dataSource={store.approvals}
                  columns={approvalColumns}
                  loading={store.loadingApprovals}
                  size="middle"
                  locale={{ emptyText: <Empty description="当前没有待审批的动作" /> }}
                />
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
          const v = await form.validateFields()
          await store.createTask(v)
          setNewOpen(false)
          form.resetFields()
          message.success('任务已创建并派单')
        }}
      >
        <Form form={form} layout="vertical" style={{ marginTop: 12 }}>
          <Form.Item name="title" label="标题" rules={[{ required: true }]}>
            <Input placeholder="例如: 提交 8 月差旅报销" />
          </Form.Item>
          <Form.Item name="employee_id" label="派给哪个员工" rules={[{ required: true }]}>
            <Select
              options={store.employees.map((e) => ({
                value: e.employee_id,
                label: `${e.display_name} — ${e.title}`,
              }))}
              placeholder="选择受理员工"
            />
          </Form.Item>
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
