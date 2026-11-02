/**
 * dagTopology.ts — Supervisor 编排图的真实拓扑快照 (22 节点 / 62 边)
 *
 * ⭐ 数据来源: deliverables/engineering-assurance/
 *   langgraph-supervisor-topology-2026-10-24.mmd (由
 *   backend/scripts/dev/dump_supervisor_topology.py 从运行期真图导出,
 *   2026-10-27 重导: 补上 2026-10-26 新增的 front_desk_employee 岗位,
 *   以及主管咨询回环 supervisor→全部 7 个员工节点的条件边)。
 *   本文件是它的**前端投影** (加了布局坐标与节点分类), 不是手编示意 ——
 *   重导后真图为 22 节点 (含 __start__/__end__) / 62 边 (主链 8 + 条件 54)。
 *   ⚠️ 这份快照会过期: 加员工 / 改编排后必须重跑 dump 脚本并同步本文件,
 *   tests/dagTopologySync.test.ts 会把本文件与 .mmd 逐条比对。
 *
 * ⚠️ 图里没有独立的"工具节点": 工具调用全部经 ActionBus 收口 (risk 四档 +
 *   幂等键), 落在 task_actions 审计表里 —— 编排页的「ActionBus 审计」页签
 *   就是工具节点视图。别往图里手造不存在的节点。
 *
 * 节点分类 → 颜色映射在 DagCanvas.tsx (经 cssToken 读 token, 双主题跟随)。
 */

export type DagNodeType =
  | 'entry'    // __start__ / __end__
  | 'planner'  // 规划/调度: intent / entity / supervisor / employee_dispatch / handoff
  | 'agent'    // 业务 SubAgent: knowledge / business / troubleshooting / claim / general
  | 'employee' // 数字员工节点 (7 岗位)
  | 'hitl'     // HITL 中断门: diagnostic_gate (interrupt 挂图)
  | 'gate'     // 合规/审批闸: safety_compliance (强制收敛红线)
  | 'fusion'   // 答案融合: answer_fusion

export interface DagNode {
  id: string
  /** 展示名 (缩写让节点盒不至于太宽) */
  label: string
  type: DagNodeType
  x: number
  y: number
}

export interface DagEdge {
  from: string
  to: string
  /** 主链路边有极简流动动画; 条件边静止虚线 (动效克制纪律) */
  main?: boolean
}

export const DAG_VIEWBOX = { width: 1400, height: 620 }
export const DAG_NODE_W = 150
export const DAG_NODE_H = 32

/** 节点清单 (坐标 = 分层布局: 越靠右越接近答案出口)。 */
export const DAG_NODES: DagNode[] = [
  { id: '__start__', label: 'start', type: 'entry', x: 16, y: 330 },
  { id: 'intent_recognition', label: 'intent 意图', type: 'planner', x: 180, y: 330 },
  { id: 'entity_extraction', label: 'entity 实体', type: 'planner', x: 350, y: 110 },
  { id: 'employee_dispatch', label: '员工派单', type: 'planner', x: 350, y: 330 },
  { id: 'general_conversation', label: '闲聊短路', type: 'agent', x: 350, y: 550 },
  { id: 'supervisor', label: 'supervisor 调度', type: 'planner', x: 530, y: 80 },
  // 员工列: 7 岗位 (2026-10-26 起含虚拟前台), 顺序 = employee_id 字典序
  { id: 'finance_employee', label: '财务专员', type: 'employee', x: 530, y: 200 },
  { id: 'front_desk_employee', label: '虚拟前台', type: 'employee', x: 530, y: 248 },
  { id: 'hr_assistant_employee', label: 'HR 助理', type: 'employee', x: 530, y: 296 },
  { id: 'it_support_employee', label: 'IT 支持', type: 'employee', x: 530, y: 344 },
  { id: 'ops_employee', label: '运营专员', type: 'employee', x: 530, y: 392 },
  { id: 'researcher_employee', label: '深度研究员', type: 'employee', x: 530, y: 440 },
  { id: 'sales_employee', label: '销售专员', type: 'employee', x: 530, y: 488 },
  { id: 'knowledge_agent', label: '知识管家', type: 'agent', x: 710, y: 30 },
  { id: 'business_agent', label: '业务专家', type: 'agent', x: 710, y: 90 },
  { id: 'troubleshooting', label: 'IT 工程师', type: 'agent', x: 710, y: 150 },
  { id: 'claim_agent', label: '工单专员', type: 'agent', x: 710, y: 210 },
  { id: 'diagnostic_gate', label: 'HITL 诊断门', type: 'hitl', x: 890, y: 150 },
  { id: 'handoff', label: '转交仲裁', type: 'planner', x: 890, y: 560 },
  { id: 'safety_compliance', label: 'safety 合规闸', type: 'gate', x: 1060, y: 300 },
  { id: 'answer_fusion', label: 'fusion 答案融合', type: 'fusion', x: 1060, y: 480 },
  { id: '__end__', label: 'end', type: 'entry', x: 1230, y: 480 },
]

/** 边清单 (与 2026-10-27 重导的 mmd 逐条对应: --> 为主边, -.-> 为条件边)。 */
export const DAG_EDGES: DagEdge[] = [
  { from: '__start__', to: 'intent_recognition', main: true },
  { from: 'business_agent', to: 'safety_compliance', main: true },
  { from: 'claim_agent', to: 'safety_compliance', main: true },
  { from: 'diagnostic_gate', to: 'safety_compliance', main: true },
  { from: 'employee_dispatch', to: 'finance_employee' },
  { from: 'employee_dispatch', to: 'front_desk_employee' },
  { from: 'employee_dispatch', to: 'hr_assistant_employee' },
  { from: 'employee_dispatch', to: 'it_support_employee' },
  { from: 'employee_dispatch', to: 'ops_employee' },
  { from: 'employee_dispatch', to: 'researcher_employee' },
  { from: 'employee_dispatch', to: 'safety_compliance' },
  { from: 'employee_dispatch', to: 'sales_employee' },
  { from: 'entity_extraction', to: 'business_agent' },
  { from: 'entity_extraction', to: 'claim_agent' },
  { from: 'entity_extraction', to: 'knowledge_agent' },
  { from: 'entity_extraction', to: 'supervisor' },
  { from: 'entity_extraction', to: 'troubleshooting' },
  { from: 'finance_employee', to: 'handoff' },
  { from: 'finance_employee', to: 'safety_compliance' },
  { from: 'front_desk_employee', to: 'handoff' },
  { from: 'front_desk_employee', to: 'safety_compliance' },
  { from: 'general_conversation', to: 'safety_compliance', main: true },
  { from: 'handoff', to: 'finance_employee' },
  { from: 'handoff', to: 'front_desk_employee' },
  { from: 'handoff', to: 'hr_assistant_employee' },
  { from: 'handoff', to: 'it_support_employee' },
  { from: 'handoff', to: 'ops_employee' },
  { from: 'handoff', to: 'researcher_employee' },
  { from: 'handoff', to: 'safety_compliance' },
  { from: 'handoff', to: 'sales_employee' },
  { from: 'hr_assistant_employee', to: 'handoff' },
  { from: 'hr_assistant_employee', to: 'safety_compliance' },
  { from: 'intent_recognition', to: 'answer_fusion' },
  { from: 'intent_recognition', to: 'employee_dispatch' },
  { from: 'intent_recognition', to: 'entity_extraction' },
  { from: 'intent_recognition', to: 'general_conversation' },
  { from: 'it_support_employee', to: 'handoff' },
  { from: 'it_support_employee', to: 'safety_compliance' },
  { from: 'knowledge_agent', to: 'safety_compliance', main: true },
  { from: 'ops_employee', to: 'handoff' },
  { from: 'ops_employee', to: 'safety_compliance' },
  { from: 'researcher_employee', to: 'handoff' },
  { from: 'researcher_employee', to: 'safety_compliance' },
  { from: 'safety_compliance', to: 'answer_fusion' },
  { from: 'safety_compliance', to: 'supervisor' },
  { from: 'sales_employee', to: 'handoff' },
  { from: 'sales_employee', to: 'safety_compliance' },
  { from: 'supervisor', to: 'business_agent' },
  { from: 'supervisor', to: 'claim_agent' },
  { from: 'supervisor', to: 'finance_employee' },
  { from: 'supervisor', to: 'front_desk_employee' },
  { from: 'supervisor', to: 'general_conversation' },
  { from: 'supervisor', to: 'hr_assistant_employee' },
  { from: 'supervisor', to: 'it_support_employee' },
  { from: 'supervisor', to: 'knowledge_agent' },
  { from: 'supervisor', to: 'ops_employee' },
  { from: 'supervisor', to: 'researcher_employee' },
  { from: 'supervisor', to: 'safety_compliance' },
  { from: 'supervisor', to: 'sales_employee' },
  { from: 'supervisor', to: 'troubleshooting' },
  { from: 'troubleshooting', to: 'diagnostic_gate', main: true },
  { from: 'answer_fusion', to: '__end__', main: true },
]

/** 图例 (类型 → 中文名), 渲染顺序即展示顺序。 */
export const DAG_LEGEND: { type: DagNodeType; label: string }[] = [
  { type: 'planner', label: '规划/调度' },
  { type: 'agent', label: 'SubAgent' },
  { type: 'employee', label: '数字员工' },
  { type: 'hitl', label: 'HITL 中断' },
  { type: 'gate', label: '合规/审批闸' },
  { type: 'fusion', label: '答案融合' },
  { type: 'entry', label: '入口/出口' },
]
