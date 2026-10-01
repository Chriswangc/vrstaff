"""
================================================================
模块名: app/domain/employees_profiles/hr_assistant.py
作用: HR 助理员工的岗位声明（P0 第二个虚拟员工）
级别: 数字员工重构 P0-C2b
对应 SPEC: 重构计划 §2.4 员工注册 / §5.1 tests/graph/test_employee_nodes.py

设计思路:
  1. 为什么 HR 助理**不**放进 app/domain/profiles/?
     → domain profile 描述的是**一个领域的知识与话术**: 意图集合、实体类型、
       图谱标签集、合规文案、转人工受理组。HR 域需要一整套**新的**意图/实体/
       图谱标签, 与 IT 域的 KG 标签集(schema_version 内的契约)不是同一份。
       而 P0 的目标只是让"多员工转交"这件事在图里跑通, 不是把 HR 域的
       知识与评估集一次做完。
     → 所以这里只声明**岗位**(它是谁、落在哪个节点、能转给谁、能调哪些
       MCP server), 领域内容留到 P1 补齐 profile。这样 P0 交付的是
       「机制跑通」而不是「假装领域内容也做好了」。

  2. handoff_targets 为什么这么配:
     → it_support 那边还没声明往 HR 转, 所以这里的单向边不构成环。
       反向(it_support → hr_assistant)由 domain/profiles/it_support.py
       的 EMPLOYEE 声明补上 —— 边的**声明位置**跟着"谁更清楚对方能干什么"
       走, 不集中到一处, 免得改一个岗位要去改别人家的文件。
================================================================
"""

EMPLOYEE = {
    "employee_id": "hr_assistant",
    "display_name": "HR 助理",
    "title": "人事行政专员",
    # 落到 supervisor.py 里注册的图节点名(不是 employee_id, 两者是不同命名空间)
    "node": "hr_assistant_employee",
    # P0 只登记一条边: HR → IT(申请系统权限需要 IT 受理)
    "handoff_targets": ("it_support",),
    # 绑定的 MCP server(extensions.id)。P0 尚未建 mock server, 留空 ——
    # 留空是"没有能力", 与"有一个没标注风险的能力"(会被按 DESTRUCTIVE
    # 等审批)是完全不同的两件事, 别混淆。
    "mcp_servers": (),
    # 风险收紧白名单: 只能比基线更严, 放宽会在 build_registry 被拒
    "risk_overrides": {},
}
