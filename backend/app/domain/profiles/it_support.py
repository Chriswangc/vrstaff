"""
================================================================
模块名: app/domain/profiles/it_support.py
作用: IT 支持域 profile —— 现有行为逐字节搬入（默认 profile）
================================================================
设计思路:
  1. 这个文件是**搬运**, 不是重写: 每一个字符串都能在重构前的副本里
     找到出处（注释里标了行号）。理由: "IT 域 = 默认 profile, 逐字节保兼容"
     是 Q4 的决策 —— 泛化的正确性由"重构前后行为完全一致"来证明, 而不是
     由"我觉得这样更好"来证明。
  2. ⭐ 不一致的地方**保留原样并标注**, 不趁重构之机统一:
     - "IT工程师"（ROLE_MAP）vs "IT 工程师"（_AGENT_LABELS）: 两处前端
       分别消费, 合并会改掉其中一处的显示
     - entity_linker 里 "ticket" → FAQ 映射: 语义上可疑（工单实体指向
       FAQ 节点），但改了会改变现有检索行为
     - entity_linker 里多出的 "business" → Product 键: 抽取器的 6 类里
       没有 business, 该键当前**不可达**; 由 profile 派生映射后自然消失
     这三处都已在计划 §6.1 记录, 属于独立技术债。
  3. 安全相关文案（disclaimer 等）必须与 evaluation/rules.py 同步,
     由 tests/test_disclaimer_eval_consistency.py 守住。

运行方式:
  python -m app.domain.profiles.it_support
================================================================
"""

from app.domain.spec import (
    DiagnosticSpec,
    DomainProfile,
    EntityTypeSpec,
    IntentSpec,
    KGSpec,
    RoleSpec,
    SafetySpec,
    TransferSpec,
)

# ============================================================
# 6 客服角色（chat.py ROLE_MAP:53-60 + _AGENT_LABELS:81-89 + STEP_INFO:66-78）
# ============================================================

KNOWLEDGE_ROLE = RoleSpec(
    name="知识管家", badge="知", color="#2563eb",
    step_label="知识检索", step_desc="检索系统文档与配置",
    agent_label="知识管家",
    no_result_text=(
        "抱歉，我目前的知识库中没有找到相关系统文档。"
        "建议联系运维或对应系统负责人获取配置信息。"
    ),
)

BUSINESS_ROLE = RoleSpec(
    name="业务专家", badge="业", color="#0891b2",
    step_label="业务分析", step_desc="检索业务流程文档",
    agent_label="业务专家",
    no_result_text=(
        "抱歉，我目前的知识库中没有找到相关业务流程文档。"
        "建议联系对应业务线负责人或查阅业务Wiki。"
    ),
)

TROUBLESHOOT_ROLE = RoleSpec(
    name="IT工程师", badge="技", color="#059669",
    step_label="故障匹配", step_desc="匹配故障排查方案",
    agent_label="IT 工程师",          # ⚠️ 刻意带空格，与上面 name 不同
    no_result_text=(
        "抱歉，我没有找到对应的故障排查方案。"
        "建议提供系统名称、错误码和日志片段以便进一步定位。"
    ),
    # troubleshoot.py 对 error_code 实体的特判：抽到错误码就进入取证追问
    focus_entity_types=("error_code",),
)

CLAIM_ROLE = RoleSpec(
    name="工单专员", badge="单", color="#d97706",
    step_label="工单处理", step_desc="匹配工单流程",
    agent_label="工单专员",
    no_result_text=(
        "抱歉，我没有找到对应的工单流程信息。"
        "建议直接联系 IT 服务台（内部热线 6000）或登录工单系统提交。"
    ),
)

TRANSFER_ROLE = RoleSpec(
    name="接线员", badge="线", color="#dc2626",
    step_label="转接人工", step_desc="转接人工坐席",
    agent_label="接线员",
)

GENERAL_ROLE = RoleSpec(
    name="小助手", badge="助", color="#7c3aed",
    step_label="对话处理", step_desc="理解并生成回复",
    agent_label="小助手",
)


# ============================================================
# 6 意图（intent.py:61-96 + judgment/intent.py:51-69 + supervisor.py:60-111）
# ============================================================

KNOWLEDGE = IntentSpec(
    id="knowledge",
    role=KNOWLEDGE_ROLE,
    node="knowledge_agent",
    tool_name="ask_knowledge",
    routing_desc=(
        "把问题转交给【知识管家】: 适合\"系统的事实是什么\"类问题。"
        "例如: 系统功能清单、有哪些配置项、参数是多少、接口文档、SLA 等级、两个系统的职责分工。"
    ),
    criteria="系统知识查询:系统功能、配置项清单、参数说明、接口文档、SLA等级、系统职责分工",
    # ⚠️ 与 criteria 同义不同措辞: 这是 prompt 里那一行的**原文**（中文括号）。
    #   判定模型用紧凑的冒号形式, DeepSeek prompt 用括号形式 —— 两套字面量
    #   都是重构前就写死的, 强行合并会改变 prompt 措辞, 而 intent 准确率
    #   对这段措辞敏感（knowledge/business 边界用例 G004）。
    #   ⭐ 2026-10-21: 两套措辞的**语义口径**已按 specs/agents-spec.md 对齐
    #     （见下方 §意图边界三处口径），但**字面量**仍刻意不同 ——
    #     实测证明字面量一变准确率就变，而两套都指向规约口径才是真正要修的。
    prompt_description_line="系统知识查询（系统功能、配置项清单、参数说明、接口文档、SLA 等级、系统职责分工）",
    # 空态推荐词（node 非空 → loader 强制要求）
    # ⚠️ 刻意**不逐字复用** specs/evaluation-golden-set.json 里的题: 那是评估集,
    #   出现在生产 UI 上等于把评测面公开, 调参时也容易不自觉地"对着界面里的题优化"。
    #   这里保持同域、同粒度、可答, 但措辞是重写的。
    sample_question="支付网关有哪些核心功能？",
    # ⚠️ few_shots 用**非金标实体**（风控引擎/对账服务），只教判据不教答案。
    #   用金标原题当 few_shot = 对着评测面调参，测出来的准确率是过拟合，不是能力。
    few_shots=(
        "\"风控引擎支持哪些风控策略？\" → 查系统功能清单 → knowledge",
        "\"对账服务的核对周期是多少？\" → 查系统参数 → knowledge",
    ),
)

BUSINESS = IntentSpec(
    id="business",
    role=BUSINESS_ROLE,
    node="business_agent",
    tool_name="ask_business",
    routing_desc=(
        "把问题转交给【业务专家】: 适合\"业务流程与运维制度\"类问题。"
        "例如: 权限申请流程、灰度发布流程、订单支付流程怎么走、"
        "发布管理制度规定的窗口、告警规则怎么配置。"
    ),
    criteria=(
        "业务流程与运维制度:业务流程怎么跑、权限申请流程、灰度发布流程、"
        "发布管理制度、告警规则、状态流转、业务规则"
    ),
    prompt_description_line=(
        "业务流程与运维制度（业务流程怎么跑、权限申请流程、灰度发布流程、"
        "发布管理制度、告警规则、状态流转、业务规则）"
    ),
    sample_question="订单支付流程是怎样的？",
    # ⚠️ 第一条"订单系统有哪些状态？→business"原先**错挂在 KNOWLEDGE.few_shots 下**
    #   （历史遗留：分类示例没有按意图归位）。2026-10-21 归位回 business ——
    #   它是 G015 的判据锚点, 删掉会让"订单状态机有哪些状态"翻成 knowledge。
    #   另三条用**非金标实体**（审批链路/值班制度），只教判据不教答案。
    few_shots=(
        "\"订单系统有哪些状态？\" → 问业务状态流转 → business",
        "\"支付流程从下单到成功是怎么走的？\" → 端到端业务流程 → business",
        "\"审批链路是怎么一步步流转的？\" → 讲流程步骤 → business",
        "\"值班制度规定的响应时限是什么？\" → 查制度规定 → business",
    ),
)

TROUBLESHOOT = IntentSpec(
    id="troubleshoot",
    role=TROUBLESHOOT_ROLE,
    node="troubleshooting",
    tool_name="ask_troubleshoot",
    routing_desc=(
        "把问题转交给【IT工程师】: 适合故障与异常类问题。"
        "例如: 系统报错、错误码 (ERR-XXXX)、服务不可用、性能下降、登录失败。"
    ),
    criteria="故障排查:系统报错、错误码、服务异常、性能问题、登录失败",
    prompt_description_line="故障排查（系统报错、错误码、服务异常、性能问题、登录失败）",
    # ⭐ 可直连 (2026-10-21, 方案 D2): 错误码/服务异常这类信号**没有歧义** ——
    #   profile 的判定边界白纸黑字写着"出现错误码 → troubleshoot",
    #   而 knowledge/business 的边界才是最模糊的那条线。
    #   所以 supervisor 在这里做的是"再判一次已经判清楚的事" → 纯浪费一次 LLM 往返。
    #   ⚠️ 代价: 走直连就**拿不到** supervisor 的"正文兜底直答"能力
    #   (那条路是给"不需要查资料的边界请求"用的, troubleshoot 本来就不该走)。
    direct_route=True,
    sample_question="支付网关报 ERR-SYS5001 怎么处理？",
    few_shots=(
        "\"ERR-SYS5001 报错怎么处理？\" → 错误码排查 → troubleshoot",
    ),
)

CLAIM = IntentSpec(
    id="claim",
    role=CLAIM_ROLE,
    node="claim_agent",
    tool_name="ask_claim",
    routing_desc=(
        "把问题转交给【工单专员】: 适合工单类诉求。"
        "例如: 提交工单、查询工单进度 (TKT-编号)、催办、工单升级、工单处理时效、工单提交渠道与入口地址。"
    ),
    criteria="工单服务:提交工单、查询工单进度、工单处理时效、工单升级、催办、工单提交渠道",
    prompt_description_line=(
        "工单服务（提交工单、查询工单进度、工单处理时效、工单升级、催办、工单提交渠道与入口地址）"
    ),
    # ⭐ 可直连 (2026-10-21, 方案 D2): TKT- 工单号是**强信号**, 无歧义。
    #   代价同 troubleshoot: 走直连拿不到 supervisor 的正文兜底直答 ——
    #   而工单类问题本就该由工单专员答, 那条路对它没有价值。
    direct_route=True,
    sample_question="怎么提交工单？",
    few_shots=(
        "\"我的工单 TKT-2024001 到哪一步了？\" → 工单进度查询 → claim",
        "\"怎么提交一个新工单？\" → 工单提交流程 → claim",
    ),
)

TRANSFER_INTENT = IntentSpec(
    id="transfer",
    role=TRANSFER_ROLE,
    node=None,
    tool_name=None,
    routing_desc="明确要求人工、投诉、抱怨机器人解决不了",
    criteria="转人工:明确要求人工、投诉、抱怨机器人解决不了",
    prompt_description_line="转人工（明确要求人工、投诉、抱怨机器人解决不了）",
    few_shots=("\"转人工，机器人解决不了\" → 明确要求转人工 → transfer",),
    short_circuit="answer_fusion",   # route_after_intent 直接进融合节点
)

GENERAL = IntentSpec(
    id="general",
    role=GENERAL_ROLE,
    node=None,
    tool_name=None,
    routing_desc="问候、无关话题、超出能力范围",
    criteria="闲聊:问候、无关话题、超出能力范围",
    prompt_description_line="闲聊（问候、无关话题、超出能力范围）",
    few_shots=("\"你好\" → 问候语 → general",),
    short_circuit="general_conversation",
)


# 跨意图的通用判定边界（judgment/intent.py:61-69 INTENT_INSTRUCTIONS）
# ⭐ 2026-10-21: 口径按 specs/agents-spec.md 对齐（见下方 §意图边界三处口径）。
#   判定层与图内节点现在讲的是**同一件事**，只是写法不同（判定层用『』+ 散文，
#   图内用 "" + 列表）—— 语义一致，不追求字面量一致。
INTENT_INSTRUCTIONS = (
    "判断这条企业内部知识库用户消息的主要意图。"
    "关键边界:knowledge 回答『系统的事实』(有哪些功能/有哪些配置项/参数是多少/接口文档/SLA等级/两个系统怎么分工);"
    "business 回答『流程与制度』(流程怎么走/权限申请流程/灰度发布流程/发布管理制度/告警规则怎么配置)。"
    "判据:问『是什么/有哪些/有多少/怎么分工/有什么区别』→ knowledge;"
    "问『流程怎么走/制度怎么规定/规则怎么配置』→ business。"
    "另外: 出现错误码 (ERR-XXXX) → troubleshoot; 出现工单编号 (TKT-) 或"
    "提交/催办工单/问工单时效或工单入口 → claim; 明确要求人工或真人 → transfer; 问候或无关闲聊 → general。"
)


# ============================================================
# 6 实体类型（entity.py:50-52 Literal + :100-118 prompt + entity_linker:196-204）
# ============================================================

ENTITY_TYPES = (
    EntityTypeSpec(
        type="system", kg_label="Product",
        description="内部系统/服务名称（如\"订单中心\"、\"支付网关\"、\"用户中心\"、\"数据平台\"）",
        examples=("订单中心", "支付网关", "用户中心", "数据平台"),
    ),
    EntityTypeSpec(
        type="feature", kg_label="Feature",
        description="系统功能模块（如\"支付回调\"、\"订单状态机\"、\"权限校验\"、\"灰度发布\"）",
        examples=("支付回调", "订单状态机", "权限校验", "灰度发布"),
    ),
    EntityTypeSpec(
        type="error_code", kg_label="ErrorCode",
        description="错误码（如\"ERR-SYS5001\"、\"ERR-DB3002\"、\"ERR-AUTH1001\"）",
        examples=("ERR-SYS5001", "ERR-DB3002", "ERR-AUTH1001"),
    ),
    EntityTypeSpec(
        type="policy", kg_label="Policy",
        description="运维制度/流程（如\"发布管理制度\"、\"值班制度\"、\"权限申请流程\"）",
        examples=("发布管理制度", "值班制度", "权限申请流程"),
    ),
    EntityTypeSpec(
        type="department", kg_label="Department",
        description="技术团队（如\"研发部\"、\"运维部\"、\"DBA 组\"）",
        examples=("研发部", "运维部", "DBA 组"),
    ),
    EntityTypeSpec(
        type="ticket", kg_label="FAQ",
        # ⚠️ ticket → FAQ 是 IT 域特例: 工单实体被链到 FAQ 节点。
        #    语义上可疑, 但逐字节保兼容优先（计划 §6.1 已记录为技术债）
        description="工单相关（如\"工单\"、\"TKT-2024001\"、\"工单进度\"）",
        examples=("工单", "TKT-2024001", "工单进度"),
    ),
)

KG = KGSpec(
    # kg/schema.py:16-31 + 前端 GraphView.tsx:69-74 LABEL_NAMES
    node_labels={
        "Product": "内部系统",
        "Feature": "功能模块",
        "ErrorCode": "错误码",
        "Policy": "运维制度",
        "Department": "技术团队",
        "Restriction": "系统限制",
        "FAQ": "常见问题",
        "PricePlan": "SLA 等级",
        "Document": "导入文档",
    },
    # kg/schema.py:41-53 ALL_RELATION_TYPES
    relations=(
        "HAS_FEATURE", "HAS_FAQ", "HAS_RESTRICTION", "HAS_PLAN",
        "CAUSES_ERROR", "RESOLVES", "RELATES_TO", "GOVERNS",
        "APPLIES_TO", "HANDLES", "RECOMMENDS", "REQUIRES", "MENTIONS",
    ),
)


# ============================================================
# 转人工（safety.py:40-54 + chat.py:237-238 + fusion.py:43-47）
# ============================================================
# ⚠️ 热线 6000 / 工作时间 9:00-18:00 此前有 **4 份**副本
#   (safety.py / chat.py / frontend stores/chat.ts / fusion.py),
#   其中 chat.py:210-215 的注释自己就承认是双源。现统一到 profile。

# ⚠️ 名字必须与上面的 TRANSFER_INTENT 区分开: 同名会让后定义的 TransferSpec
#   悄悄覆盖前面的 IntentSpec, 于是 profile.intents 里少一个意图,
#   而所有校验都"看起来正常"（它校验的是被覆盖后剩下的那批）
TRANSFER_SPEC = TransferSpec(
    # 按 intent 分流: 统一转 IT 服务台会让用户"转了还是找不到人"
    groups={
        "knowledge": "IT 服务台（知识与权限支持）",
        "business": "业务运营组（流程与规则咨询）",
        "troubleshoot": "IT 服务台（技术支持）",
        "claim": "工单中心（工单受理）",
        "general": "IT 服务台",
        "transfer": "IT 服务台",
    },
    hotline="6000",
    hours="工作时间 9:00-18:00",
    # ⭐ 响应时限 (2026-10-30 批次 8-P): **单点声明**。
    #   此前这句只写在下面 next_steps 的正文里, 而前端转人工卡片另写了一份
    #   ("紧急故障 15 分钟内响应") ⇒ 改时限只会改到一半。
    sla_text="受理人会在 30 分钟内（紧急故障 15 分钟）与您联系",
    # 必须是**可执行**的下一步, 不能只是一句"请联系 IT 服务台" ——
    # 用户看到"已为您转交…"之后若不知道该做什么, 对话就断在这里,
    # 表现为"转交后停止作答", 观感上像系统崩了
    next_steps=(
        "\n\n**接下来您可以：**\n"
        "1. 拨打内部热线 **6000** 转接受理人（工作时间 9:00-18:00）\n"
        "2. 把问题的**系统 / 错误码 / 影响范围**补充在对话里，受理人接手更快\n"
        "3. 受理人会在 30 分钟内（紧急故障 15 分钟）与您联系\n"
    ),
    # fusion.py:43-47
    handoff_text=(
        "好的，正在为您转接 IT 服务台。\n\n"
        "在等待期间，您可以先描述一下问题（涉及的系统、错误码、影响范围），"
        "以便工程师更快定位。\n\n"
        "> IT 服务台：内部热线 6000（工作时间 9:00-18:00）"
    ),
)


# ============================================================
# 安全（safety.py:30/33/79/82/61-67/85）
# ============================================================

SAFETY = SafetySpec(
    # ⚠️ 必须含 evaluation/rules.py:22-27 的全部关键词，否则 CI 门禁一票否决
    disclaimer=(
        "\n\n---\n以上信息仅供参考，具体以最新技术文档和系统实际配置为准。"
        "如有疑问，请联系运维或对应系统负责人。"
    ),
    ticket_timeline_notice=(
        "\n\n> 工单时效：P1 紧急 4 小时内响应，P2 优先 8 小时内响应，"
        "普通工单 2 个工作日内处理。"
    ),
    privacy_notice="\n\n> 已自动隐藏您的敏感信息。",
    confidential_notice=(
        "\n\n> 保密提醒：以上内容涉及公司内部系统信息，仅限内部团队使用，不得外传。"
    ),
    # ⚠️ 只能在"上游原始回答"里匹配, 不能匹配本层改写后的文本:
    #   disclaimer 里含"如有疑问，请联系运维"，而"联系运维"正是转人工关键词
    #   → 每次追加免责声明都会自我触发转人工
    transfer_keywords=(
        "联系运维", "联系IT服务台", "建议联系", "无法解决", "未找到",
    ),
    confidential_keywords=(
        "内部系统", "架构设计", "部署拓扑", "IP 地址", "数据库配置",
        "密钥", "生产环境", "内网",
    ),
)


# ============================================================
# 诊断能力（Q7：编排留内核，内容进 profile）
# ============================================================
# ⚠️ 诊断的 system_prompt / 取证清单 / 报告模板 全部是 IT 专属内容
#   (log_analyzer / code_search / config_checker 这套工具链)。
#   它们留在 diagnostic.py 与 diagnostic_prompt.py, 由本 profile **声明**可用。
#   之所以不整段搬进 profile: 那几个模块共 300+ 行, 且全部是 IT 语义。
#   搬进来会让 PR-3 的 diff 失去可评审性, 且对第二域没有复用价值
#   (HR 域不会用 log_analyzer)。真正需要泛化的是**能力开关**与**工具集**。

DIAGNOSTIC = DiagnosticSpec(
    enabled=True,
    # ⚠️ 必须是**真实的工具名**（app/agents/diagnostic_tools.py 注册的名字）,
    #   不是"看起来像"的名字。loader 会拿这张表与 builtin_tools() 求差集,
    #   差集非空即启动失败 —— 否则这张表就是一张永远没人验证的僵尸配置:
    #   写错了也只有在真正调用工具时才会发现, 而那时是运行期故障。
    tools=(
        "search_log_tool",     # 检索应用日志
        "search_code_tool",    # 代码仓检索
        "read_file_tool",      # 读文件
        "search_kb_tool",      # 知识库检索
        "query_db_tool",       # 只读查询
        "conclude_tool",       # 收口并给结论
        "ask_user_tool",       # 向用户追问
        "give_up_tool",        # 明确放弃
    ),
    # ⭐ 必须 ⊆ tools: 只读工具白名单是"判定调度可以预测"的子集,
    #   含终止/挂起语义的工具进去会让判定模型建议一个会中断流程的调用
    read_only_tools=(
        "search_code_tool",
        "read_file_tool",
        "search_kb_tool",
        "search_log_tool",
    ),
)


# ============================================================
# 思考面板步骤（chat.py STEP_INFO:66-78 + ANSWER_STREAM_NODES:94-100）
# ============================================================

STEPS = {
    "intent_recognition": ("意图识别", "分析您的问题类型"),
    "entity_extraction": ("信息提取", "提取关键实体"),
    # ⭐ 2026-10-26: supervisor 升级「主管」persona 后, 思考面板亮明身份 ——
    #   此前叫"智能调度", 用户不知道这个步骤背后是谁。
    "supervisor": ("主管调度", "主管为您选择最合适的 Agent 或员工，必要时发起咨询"),
    "diagnostic_gate": ("取证补充", "诊断需要你补充信息"),
    "safety_compliance": ("安全审核", "合规与脱敏检查"),
    "answer_fusion": ("组织回复", "整合并生成回答"),
    "general_conversation": ("对话处理", "理解并生成回复"),
}

# 真流式白名单: intent/entity 的 LLM 输出是元数据不是回答, 放行会污染回答区
#: 走真流式 token 的节点。
#: ⚠️ 这里**只放业务 Agent 节点**, 不含 5 个 `*_employee`。
#:   不变量由 tests/test_agent_output_keys.py::TestStreamNodesMatchOutputKeys
#:   强制: 本元组必须**严格等于** supervisor._AGENT_CLASS_BY_NODE 的键集 ——
#:   多一个说明白名单里有不存在的节点, 少一个说明某个 Agent 不会流式。
#:   员工节点属于**另一套注册表**(domain.employees), 由 api/chat.py 的
#:   _streaming_nodes() 在运行时求并集后使用, 见其注释。
ANSWER_STREAM_NODES = (
    "knowledge_agent", "business_agent", "troubleshooting",
    "claim_agent", "general_conversation",
)


# 分类 prompt 的"注意事项"补充规则（intent.py 原文的 ## 注意 小节）
# ⭐ 2026-10-21: 原来这行"业务规则/流程/状态机 → business；系统功能/配置/文档 → knowledge"
#   与 INTENT_BOUNDARY_SECTION **自相矛盾**（一个说"配置"归 knowledge，另一个
#   靠"主语"把配置判给 knowledge，把规约里的"告警规则怎么配置"钉死在 knowledge）。
#   现在两处口径一致，都是"问系统的事实 → knowledge；问流程与制度 → business"。
INTENT_NOTES = (
    "涉及错误码（ERR-XXXX）一定是 troubleshoot",
    "涉及工单（提交/进度/催办/TKT-编号/工单入口）一定是 claim",
    "问业务流程步骤与运维制度（流程怎么走/制度怎么规定/规则怎么配置）→ business",
    "问系统事实（有哪些功能/有哪些配置项/参数是多少/怎么分工）→ knowledge",
    "明确说\"转人工\"/\"真人\" → transfer",
    "问候或无关闲聊 → general",
)

# ⭐ prompt 里的跨意图边界小节 —— **逐字搬运**自重构前的 intent.py。
#
# ⚠️ 为什么必须与 INTENT_INSTRUCTIONS 分开存:
#   INTENT_INSTRUCTIONS 是给**判定模型**(Choice) 的 instructions, 用『』符号、
#   写成一段连贯散文; 这一段是给 **DeepSeek 分类 prompt** 的, 用""引号、
#   写成 4 条列表。两者语义重叠但**措辞不同, 而意图准确率对这个措辞敏感**。
#   实测: knowledge/business 边界用例 G004 长期被判成 business
#   (见 data/eval_reports/judgment_bench_*_20260928 的历史记录)。
#   既然要动这块, 就不要顺手"统一"成一套 —— 那会把一个已知的边界难题
#   变成一个没人知道原因的难题。
#
# ⭐⭐ 2026-10-21: 上面那条"不要顺手统一"的告诫, 被证明**误解了问题的层级**。
#   实测(3 轮 x 48 条, 同 prompt 连跑的噪声约 ±1 条):
#     · 旧措辞 38/38/37 → 多数票 38/48 = 79.2%
#     · 只改这一节(语义对齐规约) → **5 条一条没修好**, 反而 break 2 条
#   真正的病灶是**多处锚点互相矛盾**, 而不是"这一节写得不够好":
#     · knowledge 的描述行写着"权限申请" → G012「权限申请流程」被判 knowledge
#     · knowledge 的 few_shot「限流阈值怎么配置？→knowledge」→ G016 的模板
#     · INTENT_NOTES 写着"系统功能/配置/文档 → knowledge" → 同上
#     · knowledge 侧**没有**"职责分工"这个锚点 → G004 被判 business
#   而 specs/agents-spec.md(SDD 规约)白纸黑字写着: 知识管家"能对比不同系统的
#   职责边界(订单中心 vs 支付网关的分工)", 业务专家"讲解订单支付、**权限申请**、
#   **灰度发布**等业务流程及对应的运维制度"。**标注是对的, profile 偏离了规约。**
#   结论: 改口径 = 改**三处**(图内 prompt / supervisor 派单 routing_desc /
#   判定层 criteria+instructions), 少改一处就还是打架。
# ⚠️ 末尾的换行是**有意保留**的: 拼 prompt 时这一段是作为一个列表元素插入的
#   (agents/intent.py: `lines += ["", p.intent_boundary_section]`),
#   段内自带的换行会让它与下一节之间出现两个空行。
#   ⚠️ 别"顺手清掉": 2026-10-21 的多轮实测(3 轮 x 48 条)是在**带这个换行**的
#   措辞上跑出来的(79.2% → 91.7%), 删掉它 prompt 就不是同一份, 数字不再适用。
INTENT_BOUNDARY_SECTION = """## knowledge vs business 的边界（关键！）
- knowledge 回答"系统的事实"：有哪些功能/有哪些配置项/参数是多少/接口文档/SLA 等级/两个系统怎么分工
- business 回答"流程与制度"：流程怎么走/流程步骤/制度规定的窗口/规则怎么配置
- 判据：问"是什么/有哪些/有多少/怎么分工/有什么区别" → knowledge；问"流程怎么走/制度怎么规定/规则怎么配置" → business
"""


# ============================================================
# 空态展示文案（由 /api/profile 下发，前端不再持有领域文案）
# ============================================================
# ⚠️ 能力清单必须与 intents 对齐 —— 少写一个, 用户在空态就看不到那个能力;
#   多写一个, 界面上会出现一个根本路由不到的能力, 白白浪费一次会话。
#   顺序刻意按"业务问题 → 知识问题 → 排障 → 工单"而非 intents 声明顺序:
#   排障是最需要引导的, 但放在第一条会让整个空态看起来又变成"故障助手"。
# ⭐ 2026-10-26: 通用对话 = 主管对话(supervisor 链路), 欢迎语亮明主管身份 ——
#   此前写"企业知识助手", 与员工名册里的主管对不上号。
# ⭐⭐ 2026-10-29 批次 8-E: **主管身份与能力清单必须同时在场**。
#   8-C 换文案时只留下了主管身份、**把能力清单整段丢了** ⇒ 空态不再告诉用户
#   "这个助手能干什么"(只剩"我会派单")⇒ 守卫 test_profile_endpoint.py 直接报红。
#   ⇒ 一句话说完两件事: **我是谁** + **我能办什么**。
WELCOME_TITLE = "您好，我是主管"
WELCOME_DESCRIPTION = (
    "团队的主管：把您的问题派给最合适的专业 Agent 或虚拟员工，必要时发起咨询并综合作答。"
    "可办理：知识查询 · 业务流程 · 故障排查 · 工单服务"
)


IT_SUPPORT = DomainProfile(
    name="it_support",
    schema_version=1,
    intents=(KNOWLEDGE, BUSINESS, TROUBLESHOOT, CLAIM, TRANSFER_INTENT, GENERAL),
    entity_types=ENTITY_TYPES,
    kg=KG,
    transfer=TRANSFER_SPEC,
    safety=SAFETY,
    intent_instructions=INTENT_INSTRUCTIONS,
    intent_notes=INTENT_NOTES,
    intent_boundary_section=INTENT_BOUNDARY_SECTION,
    # fusion.py:56-63 的取值优先级
    fusion_priority=(
        "business", "knowledge", "troubleshoot", "claim", "supervisor", "general",
    ),
    diagnostic=DIAGNOSTIC,
    steps=STEPS,
    answer_stream_nodes=ANSWER_STREAM_NODES,
    welcome_title=WELCOME_TITLE,
    welcome_description=WELCOME_DESCRIPTION,
)

# loader 约定的导出名
PROFILE = IT_SUPPORT

# ============================================================
# 数字员工声明 (P0-C2b)
# ============================================================
# 与 PROFILE 并存: PROFILE 讲"IT 域的知识与话术", EMPLOYEE 讲"这个岗位是谁、
# 落在哪个节点、能转给谁"。两者正交, 所以加一个员工不必动上面的领域内容。
#
# ⚠️ 只登记**出边**。反向的 hr_assistant → it_support 写在
#   app/domain/employees_profiles/hr_assistant.py 里 —— 边的声明位置跟着
#   "谁更清楚对方能干什么"走, 不集中到一处, 免得改一个岗位要去改别人家文件。
#   顺带: 这两条边合成后是 **DAG 不是环**, 否则加载期就会被防环逻辑拒掉。
EMPLOYEE = {
    "employee_id": "it_support",
    "display_name": "IT 服务台",
    "title": "技术支持工程师",
    "node": "it_support_employee",
    # ⭐ 员工的确定性意图 (2026-10-21): 员工路径不跑 intent 的 LLM,
    #   这个值就是该岗位的意图来源。it_support 承接的是"故障排查"这类
    #   技术问题 → troubleshoot。
    #   ⚠️ 必须是**当前 profile 声明过的意图 id**, 否则 safety 层按 intent
    #   分流转人工时会落到不存在的受理组(统一兜底成 general)。
    "intent": "troubleshoot",
    # ⭐ 双向转交(it↔hr)是**产品真正需要**的形态: 员工问"我能休几天假",
    #   IT 发现自己不是对的岗位, 就该转回 HR。所以两条出边都写。
    #
    #   ⚠️ 这要求防环判定区分**有向**环与"长度 2 的往返"。
    #     在图论里 a→b 且 b→a 确实是一个环, 但对 handoff 语义它恰恰是合法的:
    #     两个人工岗位互相转办是现实需求。真正要拦的是"转来转去回不到起点"
    #     的**有向**回路 A→B→C→A。
    #     曾经把长度 2 的往返也当环拒掉, 后果是: 唯一符合直觉的 handoff 配置
    #     在加载期直接起不来, 逼得我把出边删掉 —— 于是"IT 也能转 HR"这个
    #     能力消失了, 而报错信息只说"成环", 完全指不出真正的问题(判定模型
    #     用错了)。改成有向环判定后才把这两种形态区分开。
    "handoff_targets": ("hr_assistant",),
    "risk_overrides": {},
    # 头像键 + 一句话职责 (前端名册卡 / 工作台 header 用)。
    # ⚠️ it_support 是**唯一没有绑定 MCP server** 的员工, 前端据此显示
    #   "仅使用共享知识库" —— 那是真实能力边界, 不是缺失。
    "avatar": "it_support",
    "description": "系统故障排查 / 权限申请 / 内部系统咨询",
    # ⭐ 能力清单 = system_prompt 与"你能干什么"自述的唯一真相源
    #   (agents/employee_prompt.py 从这里组合生成 prompt)。
    "duties": (
        "排查系统故障: VPN / 网络 / 应用异常, 给出可执行的排查步骤",
        "解答内部系统操作: 系统怎么用、功能在哪、配置怎么改",
        "办理权限与账号申请: OA / SSO / 业务系统的权限开通指引",
        "工单受理与流转: 判断该走哪类工单、提交到哪个支持组",
        "内部系统咨询: 架构、部署、账号权限等问题的说明",
    ),
}
