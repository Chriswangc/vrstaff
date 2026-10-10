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
  Empty,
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
} from 'antd'
import { PlusOutlined } from '@ant-design/icons'
import { EmployeeAvatar } from './EmployeeAvatar'
import EmployeeStatusChip from './EmployeeStatusChip'
import ChatWindow from './ChatWindow'
import { useWorkforceStore, STATUS_LABELS, RISK_LABELS, TERMINAL_STATUSES } from '../stores/workforce'
import { getTaskActions, type TaskStatus, type EmployeeItem, type TaskActionItem } from '../api/tasks'
// 语义色唯一出处 (employeesTokens 只保留 canvas 场景的 cssToken/CHART_ACCENT)
import { RISK_TONES, statusTone } from '../theme/semantic'

export default function EmployeeWorkspace({ employee }: { employee: EmployeeItem }) {
  const store = useWorkforceStore()
  const [tab, setTab] = useState('chat')
  const [newOpen, setNewOpen] = useState(false)
  const [form] = Form.useForm()

  useEffect(() => {
    void store.loadTasks({ employee_id: employee.employee_id })
    void store.loadRoster()
  }, [employee.employee_id])

  const myTasks = useMemo(
    () => store.tasks.filter((t) => t.employee_id === employee.employee_id),
    [store.tasks, employee.employee_id]
  )

  const caps = employee.capabilities ?? []

  // 工作态判定: 名册快照(status)或本人任务列表里还有非终态任务都算"工作中"。
  // ⭐ 任务列表比名册快照实时 —— 刚派出去的任务立刻反映, 不用等 30s 轮询。
  const workingNow =
    employee.status === 'busy' ||
    myTasks.some((t) => !TERMINAL_STATUSES.includes(t.status))

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      {/* ---------- 员工头部 ---------- */}
      <header
        style={{
          padding: 'var(--space-5) var(--space-6)',
          borderBottom: '1px solid var(--border-subtle)',
          display: 'flex',
          alignItems: 'center',
          gap: 16,
          flexShrink: 0,
        }}
      >
        <EmployeeAvatar
          employeeId={employee.avatar || employee.employee_id}
          size={64}
          status={employee.status}
          title={employee.display_name}
        />
        <div style={{ minWidth: 0, flex: 1 }}>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 'var(--space-2)', minWidth: 0 }}>
            <h1
              style={{
                margin: 0,
                fontFamily: 'var(--font-display)',
                fontSize: 'var(--text-xl)',
                fontWeight: 600,
                letterSpacing: '-0.02em',
                color: 'var(--text-primary)',
                whiteSpace: 'nowrap',
              }}
            >
              {employee.display_name}
            </h1>
            <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)' }}>
              {employee.title}
            </span>
            <EmployeeStatusChip status={employee.status} working={workingNow} />
          </div>
          <div
            style={{
              fontSize: 'var(--text-sm)',
              color: 'var(--text-tertiary)',
              marginTop: 'var(--space-1)',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {employee.description || '职责尚未在名册中声明。'}
          </div>
        </div>

        <Space size={6} style={{ flexShrink: 0 }}>
          {caps.length === 0 ? (
            <Tooltip title="该员工没有绑定任何 MCP server，只使用共享知识库检索。">
              <Tag
                style={{
                  background: 'transparent',
                  borderColor: 'var(--border-default)',
                  color: 'var(--text-tertiary)',
                }}
              >
                仅共享知识库
              </Tag>
            </Tooltip>
          ) : (
            caps.map((c) => (
              <Tooltip key={c.server_id} title={`风险档：${RISK_LABELS[c.risk]?.text ?? c.risk}（server 级）`}>
                <Tag
                  style={{
                    background: 'transparent',
                    borderColor: 'var(--border-default)',
                    color: RISK_TONES[c.risk] ?? 'var(--text-tertiary)',
                  }}
                >
                  {c.name}
                </Tag>
              </Tooltip>
            ))
          )}
        </Space>
      </header>

      {/* ---------- 三个 tab ---------- */}
      <div style={{ flex: 1, minHeight: 0, overflow: 'hidden' }}>
        <Tabs
          activeKey={tab}
          onChange={setTab}
          // ⭐ workspace-tabs 的 flex 链写在 tokens.css(见那里的注释):
          //   Tabs 自身要 flex 列 + 内容区 flex:1, 否则"对话" tab 里
          //   ChatWindow 的 height:100% 找不到确定的父高度, 输入框又会
          //   退回"贴在消息下方浮着"。滚动交给内容区, 三个 tab 共用。
          className="workspace-tabs"
          style={{ padding: '0 var(--space-6)' }}
          items={[
            {
              key: 'chat',
              label: '对话',
              children: (
                // ⚠️ 不写 calc(100vh - NNNpx): 那个 N 是头部 + Tabs 高度的手工缝合,
                //   任何一处改尺寸就会慢慢漂移。让 flex 自己分配。
                <div
                  style={{
                    height: '100%',
                    minHeight: 0,
                    overflow: 'hidden',
                    display: 'flex',
                  }}
                >
                  <div style={{ flex: 1, minWidth: 0, minHeight: 0 }}>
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
              label: `任务 (${myTasks.length})`,
              children: (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                    <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
                      {myTasks.length === 0
                        ? '还没有交办过任务。'
                        : `共 ${myTasks.length} 个任务，其中 ${myTasks.filter((t) => !TERMINAL_STATUSES.includes(t.status)).length} 个进行中。`}
                    </span>
                    <Button
                      size="small"
                      icon={<PlusOutlined />}
                      onClick={() => setNewOpen(true)}
                    >
                      交办任务
                    </Button>
                  </div>
                  <TaskBoard tasks={myTasks} />
                </div>
              ),
            },
            {
              key: 'ledger',
              label: '动作账本',
              children: <ActionLedger tasks={myTasks} />,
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
          const v = await form.validateFields()
          await store.createTask({
            title: v.title,
            employee_id: employee.employee_id,
            goal: v.goal ?? '',
            acceptance_criteria: v.acceptance_criteria ?? '',
          })
          setNewOpen(false)
          form.resetFields()
        }}
      >
        <Form form={form} layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item name="title" label="任务标题" rules={[{ required: true, message: '请填写任务标题' }]}>
            <Input placeholder="例如：整理本周工单超时原因" />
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
function TaskBoard({ tasks }: { tasks: ReturnType<typeof useWorkforceStore.getState>['tasks'] }) {
  const store = useWorkforceStore()
  const selected = tasks.find((t) => t.task_id === store.selectedTaskId)

  if (tasks.length === 0) {
    return (
      <Empty
        style={{ padding: '48px 24px' }}
        description={
          <span style={{ color: 'var(--text-secondary)' }}>
            还没有交办过任务。
            <br />
            点右上角「交办任务」派第一个活给他 —— 派单是员工系统里最高频的动作。
          </span>
        }
      />
    )
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(320px, 1fr) minmax(0, 1.2fr)', gap: 16 }}>
      <div style={{ minWidth: 0 }}>
        <Table
          rowKey="task_id"
          dataSource={tasks}
          size="small"
          pagination={false}
          loading={store.loadingTasks}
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
                <span style={{ display: 'block', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {t}
                </span>
              ),
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 88,
              render: (s: TaskStatus) => (
                <span style={{ color: statusTone(s), fontSize: 'var(--text-xs)' }}>
                  {STATUS_LABELS[s] ?? s}
                </span>
              ),
            },
          ]}
        />
      </div>

      <div style={{ minWidth: 0 }}>
        {!selected ? (
          <Empty
            style={{ padding: '48px 24px' }}
            description={<span style={{ color: 'var(--text-tertiary)' }}>左侧选一个任务，看它的动作账本与状态流转</span>}
          />
        ) : (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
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
            </Card>

            <Card size="small" title="动作账本" styles={{ body: { padding: 0 } }}>
              <Table
                rowKey="id"
                dataSource={store.selectedActions}
                size="small"
                pagination={false}
                locale={{ emptyText: '这个任务还没有执行任何动作。' }}
                columns={[
                  { title: '#', dataIndex: 'step_index', width: 40 },
                  {
                    title: '工具',
                    dataIndex: 'tool_name',
                    render: (t: string) => (
                      <code style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)' }}>{t}</code>
                    ),
                  },
                  {
                    title: '风险',
                    dataIndex: 'risk_level',
                    width: 76,
                    render: (r: string) => (
                      <span style={{ color: RISK_TONES[r] ?? 'var(--text-tertiary)', fontSize: 'var(--text-xs)' }}>
                        {RISK_LABELS[r]?.text ?? r}
                      </span>
                    ),
                  },
                  {
                    title: '结果',
                    dataIndex: 'status',
                    width: 96,
                    render: (s: string) => (
                      <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>{s}</span>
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
                    <span style={{ fontSize: 'var(--text-sm)' }}>
                      {STATUS_LABELS[ev.to_status as TaskStatus] ?? ev.to_status}
                      {ev.actor && (
                        <span style={{ color: 'var(--text-tertiary)' }}> · {ev.actor}</span>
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
function ActionLedger({ tasks }: { tasks: ReturnType<typeof useWorkforceStore.getState>['tasks'] }) {
  const [actionsByTask, setActionsByTask] = useState<Record<string, TaskActionItem[]>>({})
  const [loading, setLoading] = useState(false)
  const [openTaskId, setOpenTaskId] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    if (tasks.length === 0) {
      setActionsByTask({})
      return
    }
    setLoading(true)
    void (async () => {
      // 任务数在 demo 场景是个位数, 串行拉避免打爆并发
      const collected: Record<string, TaskActionItem[]> = {}
      for (const t of tasks) {
        try {
          collected[t.task_id] = await getTaskActions(t.task_id)
        } catch {
          // 单个任务失败不该让整个账本空掉
          collected[t.task_id] = []
        }
        if (cancelled) return
      }
      if (!cancelled) setActionsByTask(collected)
    })().finally(() => {
      if (!cancelled) setLoading(false)
    })
    return () => {
      cancelled = true
    }
  }, [tasks])

  if (tasks.length === 0) {
    return (
      <Empty
        style={{ padding: '48px 24px' }}
        description={
          <span style={{ color: 'var(--text-secondary)' }}>
            还没有任何任务，因此没有动作可查。
            <br />
            交办任务后，他每一步工具调用都会记在这里。
          </span>
        }
      />
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {loading && actionsByTask[tasks[0]?.task_id] === undefined ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 'var(--space-8)' }}>
          <Spin size="small" />
        </div>
      ) : null}

      {tasks.map((t) => {
        const actions = actionsByTask[t.task_id]
        const expanded = openTaskId === t.task_id
        return (
          <div
            key={t.task_id}
            style={{
              border: '1px solid var(--border-subtle)',
              background: 'var(--bg-subtle)',
              borderRadius: 'var(--radius-md)',
            }}
          >
            <button
              type="button"
              onClick={() => setOpenTaskId(expanded ? null : t.task_id)}
              style={{
                width: '100%',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 12,
                padding: 12,
                background: 'transparent',
                border: 'none',
                color: 'inherit',
                font: 'inherit',
                cursor: 'pointer',
                textAlign: 'left',
              }}
            >
              <span
                style={{
                  fontSize: 'var(--text-sm)',
                  minWidth: 0,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {t.title}
              </span>
              <span style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', flexShrink: 0 }}>
                {actions && actions.length > 0 && (
                  <span className="stat-number" style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)' }}>
                    {actions.length} 步
                  </span>
                )}
                <span style={{ color: statusTone(t.status), fontSize: 'var(--text-xs)' }}>
                  {STATUS_LABELS[t.status] ?? t.status}
                </span>
              </span>
            </button>

            {expanded && (
              <div style={{ padding: '0 12px 12px' }}>
                {!actions || actions.length === 0 ? (
                  <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
                    这个任务还没有执行任何动作。
                  </span>
                ) : (
                  <Table
                    rowKey="id"
                    dataSource={actions}
                    size="small"
                    pagination={false}
                    columns={[
                      { title: '#', dataIndex: 'step_index', width: 40 },
                      {
                        title: '工具',
                        dataIndex: 'tool_name',
                        render: (tool: string) => (
                          <code style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)' }}>{tool}</code>
                        ),
                      },
                      {
                        title: '风险',
                        dataIndex: 'risk_level',
                        width: 80,
                        render: (r: string) => (
                          <span style={{ color: RISK_TONES[r] ?? 'var(--text-tertiary)', fontSize: 'var(--text-xs)' }}>
                            {RISK_LABELS[r]?.text ?? r}
                          </span>
                        ),
                      },
                      {
                        title: '结果',
                        dataIndex: 'status',
                        width: 110,
                        render: (s: string) => (
                          <span style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)' }}>{s}</span>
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
