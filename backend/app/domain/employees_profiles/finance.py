"""
================================================================
模块名: app/domain/employees_profiles/finance.py
作用: 财务专员岗位声明（P1 第三个虚拟员工）
================================================================
设计思路:
  与 hr_assistant 同构 —— 只声明**岗位**(是谁/落在哪个节点/能转给谁/
  挂载哪些能力 —— 绑定在 extensions.config.employee_id, 拓展管理里维护), 不声明领域内容。财务域的意图集/实体类型/图谱标签
  是一整套新的知识资产, 与本 slice 的"多员工机制"是两件事, 混在一起会让
  这次改动大到无法 review。

  handoff 出边: 财务 → HR(离职人员结算要 HR 确认) / IT(发票系统权限)。
  ⚠️ 出边是单向声明: 反向由对方各自的 profile 声明。加边时留意别成环 ——
  app/domain/employees.py 的 find_cycle 会在加载期拒掉, 但错误信息只会说
  "成环", 不会告诉你是哪两条边凑出来的。
"""

EMPLOYEE = {
    "employee_id": "finance",
    "display_name": "财务专员",
    "title": "财务专员",
    "node": "finance_employee",
    # ⭐ 员工的确定性意图 (2026-10-21): 财务专员承接"报销/发票/结算/预算口径"
    #   这类**业务流程与规则**问题 → business。
    "intent": "business",
    "handoff_targets": ("hr_assistant", "it_support"),
    "risk_overrides": {},
    "avatar": "finance",
    "description": "报销/发票/结算/预算口径",
    # ⭐ 岗位职责清单 = system_prompt 与"你能干什么"自述的唯一真相源
    #   (agents/employee_prompt.py 从这里组合生成 prompt)。
    "duties": (
        "解答报销审核标准: 哪些能报、额度多少、需要哪些票据",
        "发票合规校验: 抬头 / 税号 / 类别是否合规, 不合规怎么补",
        "办理离职结算: 工资 / 报销尾款 / 社保公积金的结算流程",
        "解释预算口径: 各部门预算规则、科目归属、额度查询",
        "费用标准查询: 差旅、餐饮、交通等费用的报销上限",
    ),
}
