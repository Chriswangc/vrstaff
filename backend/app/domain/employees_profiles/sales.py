"""
================================================================
模块名: app/domain/employees_profiles/sales.py
作用: 销售助理岗位声明（P1 第四个虚拟员工）
================================================================
设计思路:
  同 finance: 只声明**岗位**。销售域的知识资产(线索/商机/客户分级规则)
  属独立的领域内容, 与"多员工机制"正交。

  handoff 出边: 销售 → IT(开通演示环境) / 财务(报价与折扣审批)。
"""

EMPLOYEE = {
    "employee_id": "sales",
    "display_name": "销售助理",
    "title": "销售运营专员",
    "node": "sales_employee",
    "handoff_targets": ("it_support", "finance"),
    "mcp_servers": (),
    "risk_overrides": {},
}
