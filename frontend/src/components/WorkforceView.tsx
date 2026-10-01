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
  TERMINAL_STATUSES,
} from '../stores/workforce'
import type { TaskItem, ApprovalItem, TaskStatus } from '../api/tasks'

/** 状态徽标。终态与等审批用更醒目的色, 其余按进度深浅。 */
function statusColor(s: TaskStatus): string {
  if (s === 'FAILED') return 'red'
  if (s === 'CANCELLED') return 'default'
  if (s === 'WAITING_APPROVAL') return 'gold'
  if (s === 'DONE') return 'green'
  if (s === 'EXECUTING' || s === 'VERIFYING') return 'blue'
  return 'default'
}

function RiskTag({ level }: { level: string }) {
  const meta = RISK_LABELS[level]
  return (
    <Tooltip title={`风险档 ${level}`}>
      <Tag color={meta?.color ?? 'red'}>{meta?.text ?? level}</Tag>
    </Tooltip>
  )
}

export default function WorkforceView() {
  const { message } = AntApp.useApp()
  const store = useWorkforceStore()
  const [tab, setTab] = useState('roster')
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

  const pendingCount = store.approvals.length

  // ------------------------------------------------------------
  // 员工名册
  // ------------------------------------------------------------
  const rosterColumns = [
    {
      title: '员工',
      dataIndex: 'display_name',
      render: (_: string, e: any) => (
        <Space direction="vertical" size={0}>
          <strong>{e.display_name}</strong>
          <span style={{ fontSize: 12, opacity: 0.65 }}>{e.title}</span>
        </Space>
      ),
    },
    {
      title: 'id',
      dataIndex: 'employee_id',
      render: (v: string) => <code style={{ fontSize: 12 }}>{v}</code>,
    },
    {
      title: '可转交给',
      dataIndex: 'handoff_targets',
      render: (targets: string[]) =>
        targets?.length ? (
          <Space size={4} wrap>
            {targets.map((t) => (
              <Tag key={t} icon={<ArrowRightOutlined />}>
                {employeeName(t)}
              </Tag>
            ))}
          </Space>
        ) : (
          <span style={{ opacity: 0.5 }}>—</span>
        ),
    },
    {
      title: '挂载的 MCP server',
      dataIndex: 'mcp_servers',
      render: (v: string[]) =>
        v?.length ? (
          <Space size={4} wrap>
            {v.map((s) => (
              <Tag key={s}>{s}</Tag>
            ))}
          </Space>
        ) : (
          <Tooltip title="未挂载任何 server —— 缺省语义是'没有能力', 与'有能力但没标风险档'(会被按不可逆等审批)完全不是一回事">
            <Tag color="default">无</Tag>
          </Tooltip>
        ),
    },
  ]

  // ------------------------------------------------------------
  // 任务台
  // ------------------------------------------------------------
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
        <Tag color={statusColor(s)}>{STATUS_LABELS[s] ?? s}</Tag>
      ),
    },
    {
      title: '来源',
      dataIndex: 'source',
      render: (v: string) => <Tag>{v}</Tag>,
    },
    { title: '创建时间', dataIndex: 'created_at', width: 190 },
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

  return (
    <div style={{ padding: 16, height: '100%', overflow: 'auto' }}>
      <Tabs
        activeKey={tab}
        onChange={setTab}
        items={[
          {
            key: 'roster',
            label: `员工名册 (${store.employees.length})`,
            children: (
              <Table
                rowKey="employee_id"
                dataSource={store.employees}
                columns={rosterColumns}
                loading={store.loadingRoster}
                pagination={false}
                size="middle"
              />
            ),
          },
          {
            key: 'tasks',
            label: `任务台 (${store.tasks.length})`,
            children: (
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Space>
                  <Button icon={<ReloadOutlined />} onClick={() => store.loadTasks()}>
                    刷新
                  </Button>
                  <Button type="primary" onClick={() => setNewOpen(true)}>
                    新建任务
                  </Button>
                </Space>
                <Table
                  rowKey="task_id"
                  dataSource={store.tasks}
                  columns={taskColumns}
                  loading={store.loadingTasks}
                  size="middle"
                  onRow={(r: TaskItem) => ({
                    onClick: () => store.selectTask(r.task_id),
                    style:
                      store.selectedTaskId === r.task_id
                        ? { background: 'rgba(22,119,255,0.08)', cursor: 'pointer' }
                        : { cursor: 'pointer' },
                  })}
                />
                {selected && (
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
                              <Tag
                                color={
                                  v === 'EXECUTED'
                                    ? 'green'
                                    : v === 'FAILED'
                                      ? 'red'
                                      : v === 'PENDING_APPROVAL'
                                        ? 'gold'
                                        : 'default'
                                }
                              >
                                {v}
                              </Tag>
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
                                <span style={{ color: '#cf1322' }}>{v}</span>
                              ) : (
                                <span style={{ opacity: 0.4 }}>—</span>
                              ),
                          },
                        ]}
                      />
                    )}
                  </Card>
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
