"""
================================================================
tests/fixtures/it_support_baseline.py
IT 域 profile 的**逐字节基线**（PR-3 回归锚点）
================================================================
为什么需要这个文件
----------------------------------------------------------------
PR-3 的核心承诺是「IT 域 = 默认 profile, 逐字节保兼容」(计划 Q4)。
「逐字节」不是形容词, 它需要**可执行的证据** —— 否则重构结束时我们只能
说"我核对过, 看起来一样", 而下一周有人改了 profile 里的一个标点,
没有任何东西会变红。

所以这里冻结的是**重构前源码里的字面量**, 不是"从新 profile 读出来再断言
等于自己"(那是自证, 恒成立)。改动任一字符串 → 立刻红灯 → 强制走代码评审,
并要求显式更新基线 + 说明为什么可以变。

⚠️ 基线更新的规矩: 更新本文件时必须在同一个 PR 里写清
   「改了什么 / 为什么改 / 对用户可见的影响是什么」。
   不允许"顺手同步一下" —— 那等于放弃这个锚点。
================================================================
"""

# ---- 意图闭集与 id ----
INTENT_IDS = ("knowledge", "business", "troubleshoot", "claim", "transfer", "general")

# ---- api/chat.py ROLE_MAP:53-60 ----
ROLE_MAP = {
    "knowledge":    {"name": "知识管家", "badge": "知", "color": "#2563eb"},
    "business":     {"name": "业务专家", "badge": "业", "color": "#0891b2"},
    "troubleshoot": {"name": "IT工程师", "badge": "技", "color": "#059669"},
    "claim":        {"name": "工单专员", "badge": "单", "color": "#d97706"},
    "transfer":     {"name": "接线员",   "badge": "线", "color": "#dc2626"},
    "general":      {"name": "小助手",   "badge": "助", "color": "#7c3aed"},
}

# ---- api/chat.py STEP_INFO:66-78 ----
STEP_INFO = {
    "intent_recognition":   {"label": "意图识别", "desc": "分析您的问题类型"},
    "entity_extraction":    {"label": "信息提取", "desc": "提取关键实体"},
    "supervisor":           {"label": "智能调度", "desc": "选择最合适的专业 Agent"},
    "knowledge_agent":      {"label": "知识检索", "desc": "检索系统文档与配置"},
    "business_agent":       {"label": "业务分析", "desc": "检索业务流程文档"},
    "troubleshooting":      {"label": "故障匹配", "desc": "匹配故障排查方案"},
    "diagnostic_gate":      {"label": "取证补充", "desc": "诊断需要你补充信息"},
    "claim_agent":          {"label": "工单处理", "desc": "匹配工单流程"},
    "safety_compliance":    {"label": "安全审核", "desc": "合规与脱敏检查"},
    "answer_fusion":        {"label": "组织回复", "desc": "整合并生成回答"},
    "general_conversation": {"label": "对话处理", "desc": "理解并生成回复"},
}

# ---- api/chat.py _AGENT_LABELS:81-89 ----
# ⚠️ "IT 工程师"（带空格）与 ROLE_MAP 的 "IT工程师"（无空格）是**两份**，
#    重构前就是不一致的。这里如实冻结, 不趁重构之机统一。
AGENT_LABELS = {
    "knowledge_agent": "知识管家",
    "business_agent": "业务专家",
    "troubleshooting": "IT 工程师",
    "claim_agent": "工单专员",
    "direct": "调度器直答",
    "safety_compliance": "安全合规",
    "answer_fusion": "组织回复",
}

# ---- api/chat.py ANSWER_STREAM_NODES:94-100 ----
ANSWER_STREAM_NODES = frozenset({
    "knowledge_agent", "business_agent", "troubleshooting",
    "claim_agent", "general_conversation",
})

# ---- graph/supervisor.py TOOL_TO_NODE:98-103 / INTENT_TO_NODE:106-111 ----
TOOL_TO_NODE = {
    "ask_knowledge": "knowledge_agent",
    "ask_business": "business_agent",
    "ask_troubleshoot": "troubleshooting",
    "ask_claim": "claim_agent",
}

INTENT_TO_NODE = {
    "knowledge": "knowledge_agent",
    "business": "business_agent",
    "troubleshoot": "troubleshooting",
    "claim": "claim_agent",
}

# ---- agents/judgment/intent.py INTENT_CRITERIA:51-58 ----
INTENT_CRITERIA = {
    "knowledge": "系统知识查询:系统功能、配置方式、参数说明、权限申请、系统文档",
    "business": "业务流程咨询:业务流程怎么跑、业务规则、状态流转、端到端链路、业务逻辑",
    "troubleshoot": "故障排查:系统报错、错误码、服务异常、性能问题、登录失败",
    "claim": "工单服务:提交工单、查询工单进度、工单升级、催办",
    "transfer": "转人工:明确要求人工、投诉、抱怨机器人解决不了",
    "general": "闲聊:问候、无关话题、超出能力范围",
}

# ---- agents/safety.py:30/33/40-47/61-67/79/82/85 ----
DISCLAIMER = (
    "\n\n---\n以上信息仅供参考，具体以最新技术文档和系统实际配置为准。"
    "如有疑问，请联系运维或对应系统负责人。"
)

TICKET_TIMELINE_NOTICE = (
    "\n\n> 工单时效：P1 紧急 4 小时内响应，P2 优先 8 小时内响应，"
    "普通工单 2 个工作日内处理。"
)

TRANSFER_HANDOFF = {
    "knowledge": "IT 服务台（知识与权限支持）",
    "business": "业务运营组（流程与规则咨询）",
    "troubleshoot": "IT 服务台（技术支持）",
    "claim": "工单中心（工单受理）",
    "general": "IT 服务台",
    "transfer": "IT 服务台",
}

TRANSFER_KEYWORDS = ["联系运维", "联系IT服务台", "建议联系", "无法解决", "未找到"]

CONFIDENTIAL_KEYWORDS = [
    "内部系统", "架构设计", "部署拓扑", "IP 地址", "数据库配置",
    "密钥", "生产环境", "内网",
]

CONFIDENTIAL_NOTICE = (
    "\n\n> 保密提醒：以上内容涉及公司内部系统信息，仅限内部团队使用，不得外传。"
)

PRIVACY_NOTICE = "\n\n> 已自动隐藏您的敏感信息。"

HOTLINE = "6000"
HOURS = "工作时间 9:00-18:00"

# ---- agents/fusion.py:56-63 ----
FUSION_PRIORITY = (
    "business", "knowledge", "troubleshoot", "claim", "supervisor", "general",
)

# ---- kg/schema.py:16-31 / RelationType:41-53 ----
NODE_LABELS = {
    "Product": "内部系统",
    "Feature": "功能模块",
    "ErrorCode": "错误码",
    "Policy": "运维制度",
    "Department": "技术团队",
    "Restriction": "系统限制",
    "FAQ": "常见问题",
    "PricePlan": "SLA 等级",
    "Document": "导入文档",
}

RELATIONS = (
    "HAS_FEATURE", "HAS_FAQ", "HAS_RESTRICTION", "HAS_PLAN",
    "CAUSES_ERROR", "RESOLVES", "RELATES_TO", "GOVERNS",
    "APPLIES_TO", "HANDLES", "RECOMMENDS", "REQUIRES", "MENTIONS",
)

# ---- agents/intent.py:50-52 ----
ENTITY_TYPES = (
    "system", "feature", "error_code", "policy", "department", "ticket",
)

# ---- agents/intent.py 的分类 prompt：逐字节锚点 ----
#
# ⚠️ 为什么 prompt 也要冻结:
#   意图准确率对这段措辞敏感, 而"IT 域逐字节保兼容"(Q4)不能只覆盖常量 ——
#   prompt 是整条链路里最大的一块行为面。PR-3 一度把"## 意图类别"的描述
#   换成了判定模型那套冒号写法, 并把 knowledge/business 边界小节压成散文,
#   两者都"语义没变", 但恰好改在了已知的脆弱区(边界用例 G004)。
#   这里冻结全文, 让任何措辞改动都必须显式更新基线 + 说明理由。
#
# 注: 末两行用的是 IntentResult / "下列合法值" 而非旧版的 report_intent /
#     "六个合法值" —— 那是本次重构**之前**就已修复的 tool-calling 措辞问题
#     (见 tests/test_structured_output_fallback.py), 属既有工作区状态。
# 2026-10-01 变更 (性能深度包 C1): intent+entity 合并为一次 LLM 调用 ——
#   两次调用的输入完全相同, 合并省 1-2s TTFT。prompt 因此新增
#   "## 顺带抽取的实体"小节 + entities 输出说明; 意图分类的措辞
#   (意图清单/边界/示例/注意/「必须调用 IntentResult 工具」指令) 逐字未动。
#   按 #20: 改 LLM 基线后 judgment_bench 需重跑, 详见变更说明。
INTENT_SYSTEM_PROMPT = """你是一个企业内部知识库助手的意图识别专家。分析用户消息，判断其意图类别。

## 意图类别
- knowledge: 系统知识查询（系统功能、配置方式、参数说明、权限申请、系统文档）
- business: 业务流程咨询（业务流程怎么跑、业务规则、状态流转、端到端链路、业务逻辑）
- troubleshoot: 故障排查（系统报错、错误码、服务异常、性能问题、登录失败）
- claim: 工单服务（提交工单、查询工单进度、工单升级、催办）
- transfer: 转人工（明确要求人工、投诉、抱怨机器人解决不了）
- general: 闲聊（问候、无关话题、超出能力范围）

## knowledge vs business 的边界（关键！）
- knowledge 回答"系统是什么/怎么用"：功能列表、配置参数、申请流程
- business 回答"业务怎么运作"：支付流程、订单流转、退款规则、审批链路
- 涉及"流程"且主语是业务（订单/支付/退款/审批）→ business
- 涉及"流程"且主语是操作（申请权限/配置/发布）→ knowledge

## 分类示例（体现判定依据）
- "网关的限流阈值怎么配置？" → 查系统配置参数 → knowledge
- "订单系统有哪些状态？" → 问业务状态流转 → business
- "支付流程从下单到成功是怎么走的？" → 端到端业务流程 → business
- "ERR-SYS5001 报错怎么处理？" → 错误码排查 → troubleshoot
- "我的工单 TKT-2024001 到哪一步了？" → 工单进度查询 → claim
- "怎么提交一个新工单？" → 工单提交流程 → claim
- "转人工，机器人解决不了" → 明确要求转人工 → transfer
- "你好" → 问候语 → general

## 顺带抽取的实体
在分类的同时，从用户消息中抽取关键实体（没有则留空数组）。实体类型：
- system: 内部系统/服务名称（如"订单中心"、"支付网关"、"用户中心"、"数据平台"）
- feature: 系统功能模块（如"支付回调"、"订单状态机"、"权限校验"、"灰度发布"）
- error_code: 错误码（如"ERR-SYS5001"、"ERR-DB3002"、"ERR-AUTH1001"）
- policy: 运维制度/流程（如"发布管理制度"、"值班制度"、"权限申请流程"）
- department: 技术团队（如"研发部"、"运维部"、"DBA 组"）
- ticket: 工单相关（如"工单"、"TKT-2024001"、"工单进度"）

## 注意
- 涉及错误码（ERR-XXXX）一定是 troubleshoot
- 涉及工单（提交/进度/催办/TKT-编号）一定是 claim
- 业务规则/流程/状态机 → business；系统功能/配置/文档 → knowledge
- 明确说"转人工"/"真人" → transfer
- 问候或无关闲聊 → general

## 输出
必须调用系统提供的分类工具（IntentResult）上报分类结果，不要直接输出文本。
intent 只取下列合法值之一：knowledge、business、troubleshoot、claim、transfer、general；confidence 为 0~1 的小数，reason 用一句话说明判定依据。
entities 填抽取到的实体（type 须在上述实体类型清单内，value 为原文），没有则传空数组。"""


# ---- agents/entity.py 的实体抽取 prompt：逐字节锚点 ----
# ⚠️ 同样按原文冻结（描述行 + 结尾的"## 注意"三条），避免换措辞影响抽取。
ENTITY_SYSTEM_PROMPT_PREFIX = "你是一个企业内部技术领域的实体抽取专家。从用户消息中抽取关键实体。"
ENTITY_SYSTEM_PROMPT_SUFFIX = """## 注意
- 错误码格式 ERR-字母+数字，注意大小写完整抽取
- 系统名通常是"XX中心/XX系统/XX网关/XX平台"
- 没有明确实体时返回空数组 []"""

# ---- retrieval/entity_linker.py:196-204 type_to_label ----
# ⚠️ 这里的 "business" 键在重构前就**不可达**（抽取器的 6 类里没有 business）。
#    如实冻结, 让"键消失"这件事是一次显式的、被测试记录的决策。
ENTITY_TYPE_TO_LABEL = {
    "system": "Product",
    "feature": "Feature",
    "error_code": "ErrorCode",
    "policy": "Policy",
    "department": "Department",
    "ticket": "FAQ",
    "business": "Product",
}
