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
     → 所以这里只声明**岗位**(它是谁、落在哪个节点、能转给谁); 挂载哪些
       能力在 extensions.config 的 employee_id(拓展管理里维护), 领域内容
       留到 P1 补齐 profile。这样 P0 交付的是「机制跑通」而不是「假装
       领域内容也做好了」。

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
    # ⭐ 员工的确定性意图 (2026-10-21): 员工路径不跑 intent 的 LLM,
    #   这个值就是该岗位的意图来源。人事流程办理 = 业务规则类 → business。
    "intent": "business",
    # P0 只登记一条边: HR → IT(申请系统权限需要 IT 受理)
    "handoff_targets": ("it_support",),
    # ⭐ 员工↔MCP server 的绑定在 extensions.config 的 employee_id 字段
    #   (计划 §3), 拓展管理里维护 —— 不在 profile 里声明, 避免两处漂移。
    # 风险收紧白名单: 只能比基线更严, 放宽会在 build_registry 被拒
    "risk_overrides": {},
    # 头像键 (前端映射到 assets/employees/hr_assistant.svg; 认不出走 identicon)
    "avatar": "hr_assistant",
    "description": "入职/转正/请假/报销等人事流程办理",
    # ⭐ 岗位职责清单 = system_prompt 与"你能干什么"自述的唯一真相源
    #   (agents/employee_prompt.py 从这里组合生成 prompt)。
    "duties": (
        "办理入职流程: 材料清单、账号开通、试用期安排",
        "办理转正流程: 条件核对、审批节点、结果通知",
        "解答请假与考勤: 假别规则、审批人、销假流程",
        "解答薪酬与社保: 工资发放日、社保公积金基数与缴纳",
        "人事制度咨询: 假期、考勤、绩效、员工手册条款解释",
    ),
}
