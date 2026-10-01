"""
================================================================
模块名: app/domain/employees_profiles/finance.py
作用: 财务专员岗位声明（P1 第三个虚拟员工）
================================================================
设计思路:
  与 hr_assistant 同构 —— 只声明**岗位**(是谁/落在哪个节点/能转给谁/
  能调哪些 MCP server), 不声明领域内容。财务域的意图集/实体类型/图谱标签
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
    "handoff_targets": ("hr_assistant", "it_support"),
    "mcp_servers": (),
    "risk_overrides": {},
}
