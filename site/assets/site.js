/**
 * 公开站的执行证据选择器。
 * 只由用户点击触发；不自动轮播，不读取或伪造实时业务数据。
 */

const stages = {
  signal: {
    code: '01 / signal',
    number: '01',
    title: '先读取现场事实',
    body: '设备状态、报警与读数来自工业数据层。界面保留数据时间和来源状态，缺值显示为未知，不写成零。',
    store: 'eam / scada / ops',
    owner: '事实采集与数据目录',
    result: '数据来源、更新时间、缺失状态',
  },
  ground: {
    code: '02 / ground',
    number: '02',
    title: '把判断落在可核对的依据上',
    body: '机理规则使用受控表达式求值，文档检索保留引用，本体语义提供对象、关系与约束。引用与结论一起进入出口校验。',
    store: 'mechanism.yaml / knowledge / graph',
    owner: '工业知识与本体',
    result: '规则编号、文档引用、图谱关系',
  },
  guard: {
    code: '03 / guard',
    number: '03',
    title: '先过动作前领域闸',
    body: '领域约束与安全联锁分别检查。约束来自本体契约，联锁独立读取控制层；必需的取值缺失时拒绝放行，不补零。',
    store: 'action_gate / app.data.control',
    owner: 'L2 本体规则与 L1 安全联锁',
    result: 'DENIED 或 INTERLOCKED 及对应证据',
  },
  approval: {
    code: '04 / approval',
    number: '04',
    title: '按风险进入审批闸',
    body: '副作用统一经过 ActionBus。工具声明风险和权限，写操作携带幂等键，需要审批的动作进入任务审批，不绕开会话作用域约束。',
    store: 'ActionBus / task approvals',
    owner: '动作总线与审批状态机',
    result: '风险档、权限码、幂等键、审批状态',
  },
  execute: {
    code: '05 / execute',
    number: '05',
    title: '只让获准的工具执行',
    body: '随包 MCP 工具在动作边界之后执行。工具返回是一次调用的事实记录，业务状态是否真正改变仍由下一步核对。',
    store: 'task_actions / audit trail',
    owner: '获准工具与领域动作',
    result: '调用参数、执行结果、动作审计',
  },
  verify: {
    code: '06 / verify',
    number: '06',
    title: '把结果与预期再对一次',
    body: '执行后复核比较预期效果与实际状态，并写入验证事件。结果不符时任务升级为失败；不是把工具返回成功当成业务闭环。',
    store: 'ops.verification_events',
    owner: '执行后确定性校验',
    result: '预期效果、实际状态、复核结论',
  },
}

const panel = document.querySelector('.evidence-panel')
const controls = Array.from(document.querySelectorAll('[data-stage]'))

function renderStage(name) {
  const stage = stages[name]
  if (!stage || !panel) return
  for (const control of controls) {
    control.setAttribute('aria-selected', control.dataset.stage === name ? 'true' : 'false')
  }
  document.querySelector('#evidence-code').textContent = stage.code
  document.querySelector('#evidence-number').textContent = stage.number
  document.querySelector('#evidence-title').textContent = stage.title
  document.querySelector('#evidence-body').textContent = stage.body
  document.querySelector('#evidence-store').textContent = stage.store
  document.querySelector('#evidence-owner').textContent = stage.owner
  document.querySelector('#evidence-result').textContent = stage.result
  panel.classList.remove('is-changing')
  requestAnimationFrame(() => panel.classList.add('is-changing'))
}

for (const control of controls) {
  control.addEventListener('click', () => renderStage(control.dataset.stage))
}
