/**
 * ============================================================
 * PlanStepsCard.tsx — 「计划步骤」卡（共享组件）
 * ============================================================
 *
 * ⭐⭐ 为什么它必须**共享**（不是两个界面各写一份）:
 *   这张卡现在出现在**两个界面**里 ——
 *     · 任务台（主管看任务详情）: WorkforceView.tsx
 *     · 员工工作台（员工看自己名下的任务）: EmployeeWorkspace.tsx
 *   而「步骤的列名不许与同屏别处重名」是**界面级纪律** ⇒
 *   两份实现迟早长出两套列名 ⇒ 同一屏出现两个「状态」表头 ⇒
 *   既有的浏览器级用例 `getByRole('columnheader', {name:'状态'})` strict mode 报
 *   「resolved to 2 elements」。
 *   ⇒ **规则只写一处**（本组件），两个界面都消费它。
 *
 * ⭐ 数据来源: 任务的 `plan_json`（随任务行一起到达，**没有独立接口**）⇒
 *   「没有步骤」= **真的没有**（还没规划 / 不是工作流模式），
 *   不存在「取不到」这个状态 ⇒ 不走 fetchPhase（登记见 fetchState.ts 的豁免表）。
 *   ⚠️ 但「计划字段坏了」必须**单独说**（`parsePlanSteps` 返回可判别的两种结果）——
 *   把故障渲染成「没有步骤」就是把故障说成了事实。
 *
 * ⭐ 样式**只进样式层**（styles/plan-steps.css）—— 不许模块级样式对象。
 */

import { Alert, Card, Table } from 'antd'
import { parsePlanSteps } from '../planSteps'
import { statusTone } from '../theme/semantic'
import SemanticTag from './SemanticTag'
import { STEP_STATUS_LABELS } from '../stores/workforce'

/**
 * 「计划步骤」卡。
 *
 * @param planJson 任务的 `plan_json`（原样字符串；坏 JSON 由解析层如实报出来）
 */
export default function PlanStepsCard({
  planJson,
}: {
  planJson: string | null | undefined
}) {
  // ⚠️ 坏 JSON 与「没有步骤」必须**分开**（parsePlanSteps 返回可判别的两种结果）。
  const planParse = parsePlanSteps(planJson)
  const planSteps = planParse.ok ? planParse.steps : []

  return (
    <Card
      size="small"
      title="计划步骤"
      className="plan-steps-card"
      data-testid="task-plan-steps"
    >
      {!planParse.ok ? (
        <Alert
          type="warning"
          showIcon
          message="计划读不出来"
          description={planParse.reason}
        />
      ) : planSteps.length === 0 ? (
        <div className="plan-steps-empty">
          还没有计划步骤（任务尚未规划，或用的不是工作流模式）。
        </div>
      ) : (
        <Table
          rowKey="index"
          size="small"
          pagination={false}
          dataSource={planSteps}
          locale={{ emptyText: '没有步骤' }}
          columns={[
            { title: '#', dataIndex: 'index', width: 50 },
            { title: '步骤', dataIndex: 'title' },
            {
              title: '验收标准',
              dataIndex: 'acceptance',
              render: (v: string) => v || '—',
            },
            {
              title: '执行说明',
              dataIndex: 'instructions',
              render: (v: string) => v || '—',
            },
            {
              // ⚠️⚠️ 本卡的列名**不许与同屏别的表重名** ——
              //   任务台列表有一列叫「状态」（任务的状态），员工工作台的任务表也有；
              //   而本列是**步骤**的执行情况 ⇒ 同屏两个「状态」表头 ⇒ 用户分不清是哪个；
              //   且既有浏览器级用例用 `getByRole('columnheader', {name:'状态'})`
              //   定位任务列表的表头 ⇒ Playwright 的 name 默认**子串匹配** ⇒
              //   连「步骤状态」也会被命中 ⇒ strict mode 直接报「resolved to 2 elements」。
              //   ⇒ 所以本卡用**不含「状态」二字**的列名: 「执行情况」。
              //   （与「卡标题不重复任务标题」是同一条纪律。）
              title: '执行情况',
              dataIndex: 'status',
              width: 90,
              render: (v: string) => (
                <SemanticTag tone={statusTone(v)}>
                  {STEP_STATUS_LABELS[v] ?? v}
                </SemanticTag>
              ),
            },
            {
              // ⚠️ 同上: 「动作账本」表有一列叫「结果」（那是**动作**的结局）;
              //   本列是**步骤**的小结 ⇒ 同屏同名, 用户分不清 ⇒ 本卡用「小结」区分。
              title: '小结',
              dataIndex: 'summary',
              render: (v: string) => v || '—',
            },
          ]}
        />
      )}
    </Card>
  )
}
