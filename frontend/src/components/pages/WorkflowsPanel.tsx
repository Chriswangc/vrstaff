/**
 * ============================================================
 * components/pages/WorkflowsPanel.tsx — 自定义工作流（编排页第三页签）
 * ============================================================
 *
 * ⭐ 这一页干什么:
 *   用户在这里**自己编**一套步骤清单（标题 + 验收标准 + 执行说明），
 *   存起来；随后在「新建任务」里选中它并指派给某个员工 ⇒
 *   那个任务就按这套步骤执行（**不再**由模型现编计划）。
 *
 * ⭐⭐ 三条纪律（与仓库既有约定一致）:
 *   1. **权限码**判门控（`workflow:manage`），不按角色名
 *      —— 与后端 app/api/deps.py 同一口径（8-O 批次）。
 *   2. **「取不到」≠「没有」**: 空态走共享判定 `fetchPhase()` +
 *      `FetchNotice`，不许自己判空（8-T 批次）。
 *   3. 样式**只进样式层**（styles/views/workforce.css），不许模块级样式对象。
 */

import { useEffect, useMemo, useState } from 'react'
import {
  Button,
  Divider,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tooltip,
  message,
} from 'antd'
import { DeleteOutlined, EditOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import SemanticTag from '../SemanticTag'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'
import { useAuthStore } from '../../stores/auth'
import { useWorkflowsStore } from '../../stores/workflows'
import { useWorkforceStore } from '../../stores/workforce'
import type { WorkflowItem, WorkflowInput, WorkflowStep } from '../../api/workflows'

/**
 * ⭐ 步数上限 —— 与后端 `app/tasks/harness.py::MAX_STEPS` 同值。
 *
 * ⚠️ 这**不是**第二份真相源: 后端建工作流时会用同一把尺子再校验一次
 *   （超了 ⇒ 422 并逐条说明）⇒ 这里只是提前告诉用户，别让人白填一遍。
 */
const MAX_WORKFLOW_STEPS = 10

/** 表单里的一步（编辑态）。 */
interface StepDraft {
  title: string
  acceptance: string
  instructions: string
}

const EMPTY_STEP: StepDraft = { title: '', acceptance: '', instructions: '' }

function toDrafts(steps: WorkflowStep[] | undefined): StepDraft[] {
  if (!steps || steps.length === 0) return [{ ...EMPTY_STEP }]
  return steps.map((s) => ({
    title: s.title ?? '',
    acceptance: s.acceptance ?? '',
    instructions: s.instructions ?? '',
  }))
}

export default function WorkflowsPanel() {
  const store = useWorkflowsStore()
  const employees = useWorkforceStore((s) => s.employees)
  const userPermissions = useAuthStore((s) => s.user?.permissions)
  /** ⭐ 写工作流要 `workflow:manage`（admin + editor）；没有就别给入口。 */
  const canManage = !!userPermissions?.includes('workflow:manage')

  const [editing, setEditing] = useState<WorkflowItem | null>(null)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [defaultEmployee, setDefaultEmployee] = useState('')
  const [drafts, setDrafts] = useState<StepDraft[]>([{ ...EMPTY_STEP }])

  useEffect(() => {
    void store.load()
    // ⚠️ 只在挂载时取一次 —— store.load 是稳定引用, 不进依赖数组是对的
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const phase = fetchPhase({
    loading: store.loading,
    error: store.error,
    count: store.workflows.length,
  })

  const openCreate = () => {
    setEditing(null)
    setName('')
    setDescription('')
    setDefaultEmployee('')
    setDrafts([{ ...EMPTY_STEP }])
    setOpen(true)
  }

  const openEdit = (w: WorkflowItem) => {
    setEditing(w)
    setName(w.name)
    setDescription(w.description ?? '')
    setDefaultEmployee(w.default_employee_id ?? '')
    setDrafts(toDrafts(w.steps))
    setOpen(true)
  }

  const submit = async () => {
    if (!name.trim()) {
      message.error('工作流名称不能为空')
      return
    }
    const steps = drafts
      .map((d) => ({
        title: d.title.trim(),
        acceptance: d.acceptance.trim(),
        instructions: d.instructions.trim(),
      }))
      .filter((s) => s.title || s.acceptance || s.instructions)
    if (steps.length === 0) {
      message.error('至少写一步')
      return
    }
    const payload: WorkflowInput = {
      name: name.trim(),
      description: description.trim(),
      default_employee_id: defaultEmployee,
      steps,
    }
    try {
      if (editing) {
        await store.update(editing.workflow_id, payload)
        message.success('工作流已更新（已建任务仍按建任务时的步骤跑）')
      } else {
        await store.create(payload)
        message.success('工作流已创建')
      }
      setOpen(false)
    } catch (e: any) {
      message.error(e?.message || '保存失败')
    }
  }

  const toggleActive = async (w: WorkflowItem) => {
    try {
      await store.setActive(w.workflow_id, !w.active)
      message.success(w.active ? '已停用（新建任务时不再可选）' : '已启用')
    } catch (e: any) {
      message.error(e?.message || '操作失败')
    }
  }

  const removeWorkflow = async (w: WorkflowItem) => {
    try {
      await store.remove(w.workflow_id)
      message.success('已删除')
    } catch (e: any) {
      // ⚠️ 被任务引用过 ⇒ 后端 409 ⇒ 如实说「只能停用」，不假装删掉了
      message.error(e?.message || '删除失败（被任务引用的工作流只能停用）')
    }
  }

  const columns = useMemo(
    () => [
      { title: '名称', dataIndex: 'name', key: 'name' },
      {
        title: '步骤',
        key: 'steps',
        width: 80,
        render: (_: any, w: WorkflowItem) => `${w.steps?.length ?? 0} 步`,
      },
      {
        title: '默认员工',
        key: 'defaultEmployee',
        width: 140,
        render: (_: any, w: WorkflowItem) => {
          const emp = employees.find((e) => e.employee_id === w.default_employee_id)
          return w.default_employee_id ? (emp?.display_name ?? w.default_employee_id) : '—'
        },
      },
      { title: '版本', dataIndex: 'version', key: 'version', width: 70 },
      {
        title: '状态',
        key: 'active',
        width: 90,
        render: (_: any, w: WorkflowItem) =>
          w.active ? (
            <SemanticTag tone="var(--agent-accent)">启用中</SemanticTag>
          ) : (
            <SemanticTag tone="var(--text-tertiary)">已停用</SemanticTag>
          ),
      },
      {
        title: '操作',
        key: 'action',
        width: 160,
        render: (_: any, w: WorkflowItem) =>
          canManage ? (
            <Space size={4}>
              <Tooltip title="编辑">
                <Button
                  type="text"
                  size="small"
                  aria-label={`编辑工作流 ${w.name}`}
                  icon={<EditOutlined />}
                  onClick={() => openEdit(w)}
                />
              </Tooltip>
              <Button type="link" size="small" onClick={() => void toggleActive(w)}>
                {w.active ? '停用' : '启用'}
              </Button>
              <Tooltip title="删除">
                <Button
                  type="text"
                  size="small"
                  danger
                  aria-label={`删除工作流 ${w.name}`}
                  icon={<DeleteOutlined />}
                  onClick={() => void removeWorkflow(w)}
                />
              </Tooltip>
            </Space>
          ) : (
            <span className="workforce-wf-readonly">只读</span>
          ),
      },
    ],
    [canManage, employees],
  )

  return (
    <div className="workforce-wf-panel">
      <Space>
        <Button icon={<ReloadOutlined />} onClick={() => void store.load()}>
          刷新
        </Button>
        {canManage && (
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            新建工作流
          </Button>
        )}
      </Space>

      <Table
        rowKey="workflow_id"
        dataSource={store.workflows}
        columns={columns as any}
        loading={store.loading}
        size="small"
        pagination={false}
        // ⭐ 空态必须显式接管: 否则「取不到」与「真的没有工作流」同形
        locale={{
          emptyText: (
            <FetchNotice
              phase={phase}
              error={store.error}
              emptyText="还没有工作流 —— 建一个步骤清单，建任务时就能直接用。"
              onRetry={() => void store.load()}
            />
          ),
        }}
      />

      <Modal
        title={editing ? `编辑工作流 — ${editing.name}` : '新建工作流'}
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => void submit()}
        confirmLoading={store.saving}
        okText={editing ? '保存' : '创建'}
        width={720}
        // ⭐ 内容区自己滚 ⇒ footer（取消/创建）永远在视口内
        //   （步骤最多 10 步; antd 会锁 body 滚动 ⇒ 超出视口就够不着按钮）。
        //   样式在 styles/views/workforce.css 的 `.workforce-wf-modal` 里。
        className="workforce-wf-modal"
      >
        <div className="workforce-wf-form">
          <div>
            <div className="workforce-wf-form-label">名称</div>
            <Input
              placeholder="例如: 工单排障流程"
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
            />
          </div>
          <div>
            <div className="workforce-wf-form-label">描述（可选）</div>
            <Input
              placeholder="这条流程什么时候用（可选）"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <div>
            <div className="workforce-wf-form-label">默认执行员工（可选，建任务时可改）</div>
            <Select
              allowClear
              value={defaultEmployee || undefined}
              onChange={(v) => setDefaultEmployee(v ?? '')}
              options={employees.map((e) => ({
                value: e.employee_id,
                label: `${e.display_name} — ${e.title}`,
              }))}
              placeholder="不指定（每次建任务时选）"
            />
          </div>

          <Divider className="fe-divider-tight" />
          <div className="workforce-wf-form-label">
            步骤（最多 {MAX_WORKFLOW_STEPS} 步 · 每步都要有验收标准）
          </div>
          {drafts.map((d, i) => (
            <div key={i} className="workforce-wf-step" data-testid={`workflow-step-${i}`}>
              <div className="workforce-wf-step-head">
                <span className="workforce-wf-step-index">第 {i + 1} 步</span>
                {drafts.length > 1 && (
                  <Button
                    type="link"
                    size="small"
                    danger
                    aria-label={`删除第 ${i + 1} 步`}
                    onClick={() => setDrafts(drafts.filter((_, j) => j !== i))}
                  >
                    删除
                  </Button>
                )}
              </div>
              <Input
                placeholder="这一步做什么（标题）"
                value={d.title}
                onChange={(e) => {
                  const next = [...drafts]
                  next[i] = { ...next[i], title: e.target.value }
                  setDrafts(next)
                }}
              />
              <Input
                placeholder="这一步怎样算做完（验收标准，必填）"
                value={d.acceptance}
                onChange={(e) => {
                  const next = [...drafts]
                  next[i] = { ...next[i], acceptance: e.target.value }
                  setDrafts(next)
                }}
              />
              <Input.TextArea
                rows={2}
                placeholder="执行说明（可选）：这一步具体怎么做"
                value={d.instructions}
                onChange={(e) => {
                  const next = [...drafts]
                  next[i] = { ...next[i], instructions: e.target.value }
                  setDrafts(next)
                }}
              />
            </div>
          ))}
          <Button
            icon={<PlusOutlined />}
            disabled={drafts.length >= MAX_WORKFLOW_STEPS}
            onClick={() => setDrafts([...drafts, { ...EMPTY_STEP }])}
          >
            加一步
          </Button>
        </div>
      </Modal>
    </div>
  )
}
